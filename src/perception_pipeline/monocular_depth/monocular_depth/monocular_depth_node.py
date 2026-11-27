"""ROS 2 node: webcam (or any image topic) -> metric monocular depth.

Publishes, all with the *capture* stamp and the same frame_id, so the ApproximateTime
synchronizers in visual_odometry and kalman_filter match them exactly:
  * ``color_image_topic``  bgr8 (rectified if a calibration with distortion is given)
  * ``depth_topic``        16UC1, millimeters, 0 = invalid (same as Multisense openni_depth)
  * ``camera_info_topic``  pinhole intrinsics of the published images
  * ``depth_colormap_topic`` (optional) bgr8 visualization
  * ``pointcloud_topic``   (optional) colored PointCloud2 (x, y, z, rgb) in the optical frame
  * ``pointcloud_xyz_topic`` (optional) same points without color (x, y, z)
"""

import threading
import time
from typing import Optional

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image, PointCloud2
from std_msgs.msg import Header
import yaml

from monocular_depth.depth_utils import (CameraIntrinsics, colorize_depth, depth_m_to_mm_u16,
                                         depth_to_colored_points, intrinsics_from_calibration,
                                         intrinsics_from_fov)
from monocular_depth.ros_conversions import (image_msg_to_bgr, make_camera_info,
                                             make_pointcloud, numpy_to_image_msg)


class MonocularDepthNode(Node):

    def __init__(self):
        super().__init__('monocular_depth_node')

        p = self.declare_parameter
        # Input
        self.source = p('source', 'webcam').value                       # 'webcam' | 'topic'
        self.video_device = str(p('video_device', '0').value)           # index or /dev/videoX
        self.capture_width = p('capture_width', 640).value
        self.capture_height = p('capture_height', 480).value
        self.capture_fps = float(p('capture_fps', 30.0).value)
        self.capture_fourcc = p('capture_fourcc', 'MJPG').value
        self.input_image_topic = p('input_image_topic', '/image_raw').value
        self.input_camera_info_topic = p('input_camera_info_topic', '').value
        # Output
        self.color_image_topic = p('color_image_topic', '/webcam/image_color').value
        self.depth_topic = p('depth_topic', '/webcam/depth').value
        self.camera_info_topic = p('camera_info_topic', '/webcam/camera_info').value
        self.depth_colormap_topic = p('depth_colormap_topic', '/webcam/depth_colormap').value
        self.publish_debug_colormap = p('publish_debug_colormap', True).value
        self.pointcloud_topic = p('pointcloud_topic', '/webcam/points').value
        self.pointcloud_xyz_topic = p('pointcloud_xyz_topic', '/webcam/points_xyz').value
        self.publish_pointcloud = p('publish_pointcloud', True).value
        self.pointcloud_stride = int(p('pointcloud_stride', 2).value)  # use every n-th pixel
        self.frame_id = p('frame_id', 'webcam_optical_frame').value
        self.output_reliability = p('output_reliability', 'reliable').value  # | 'best_effort'
        self.max_rate_hz = float(p('max_rate_hz', 0.0).value)          # 0 = as fast as possible
        # Model
        self.model_id = p('model_id',
                          'depth-anything/Depth-Anything-V2-Metric-Indoor-Small-hf').value
        self.device = p('device', 'cuda').value
        self.fp16 = p('fp16', True).value
        self.input_size = p('input_size', 518).value
        # Depth post-processing
        self.min_depth = float(p('min_depth', 0.1).value)
        self.max_depth = float(p('max_depth', 20.0).value)
        self.depth_scale = float(p('depth_scale', 1.0).value)
        # Intrinsics: calibration file > input camera_info > explicit fx/fy/cx/cy > hfov estimate
        self.camera_info_file = p('camera_info_file', '').value
        self.hfov_deg = float(p('hfov_deg', 70.0).value)
        self.fx = float(p('fx', 0.0).value)
        self.fy = float(p('fy', 0.0).value)
        self.cx = float(p('cx', 0.0).value)
        self.cy = float(p('cy', 0.0).value)
        self.rectify = p('rectify', True).value

        for name in ('source', 'video_device', 'input_image_topic', 'color_image_topic',
                     'depth_topic', 'camera_info_topic', 'frame_id', 'model_id', 'device',
                     'fp16', 'input_size', 'min_depth', 'max_depth', 'depth_scale',
                     'camera_info_file', 'hfov_deg', 'rectify', 'max_rate_hz',
                     'publish_pointcloud', 'pointcloud_topic', 'pointcloud_xyz_topic',
                     'pointcloud_stride'):
            self.get_logger().info(f'{name}: {getattr(self, name)}')

        # Lazily initialised once the image size is known
        self._raw_intrinsics: Optional[CameraIntrinsics] = None
        self._out_intrinsics: Optional[CameraIntrinsics] = None
        self._maps = None
        self._calibration = self._load_calibration_file()

        # Publishers
        qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=5,
            reliability=(ReliabilityPolicy.BEST_EFFORT if self.output_reliability == 'best_effort'
                         else ReliabilityPolicy.RELIABLE))
        self.color_pub = self.create_publisher(Image, self.color_image_topic, qos)
        self.depth_pub = self.create_publisher(Image, self.depth_topic, qos)
        self.info_pub = self.create_publisher(CameraInfo, self.camera_info_topic, qos)
        self.colormap_pub = (self.create_publisher(Image, self.depth_colormap_topic, qos)
                             if self.publish_debug_colormap else None)
        self.cloud_pub = (self.create_publisher(PointCloud2, self.pointcloud_topic, qos)
                          if self.publish_pointcloud else None)
        self.cloud_xyz_pub = (self.create_publisher(PointCloud2, self.pointcloud_xyz_topic, qos)
                              if self.publish_pointcloud else None)

        # Model (loading takes a few seconds; weights are cached in the Docker image)
        from monocular_depth.depth_estimator import DepthEstimator
        self.get_logger().info(f'Loading depth model {self.model_id} ...')
        self.estimator = DepthEstimator(self.model_id, self.device, self.fp16, self.input_size,
                                        logger=self.get_logger())
        self.get_logger().info(f'Model loaded on {self.estimator.device_name} '
                               f'(dtype {self.estimator.dtype})')

        # Input
        self._lock = threading.Condition()
        self._latest_msg: Optional[Image] = None
        self._input_info: Optional[CameraInfo] = None
        self.camera = None
        if self.source == 'webcam':
            from monocular_depth.camera_source import WebcamSource
            self.camera = WebcamSource(self.video_device, self.capture_width,
                                       self.capture_height, self.capture_fps,
                                       self.capture_fourcc,
                                       now_fn=lambda: self.get_clock().now().to_msg(),
                                       logger=self.get_logger())
            self.get_logger().info(f'Camera opened: {self.camera.width}x{self.camera.height} '
                                   f'@ {self.camera.fps:.1f} fps')
            warm = self.estimator.warmup(self.camera.height, self.camera.width)
            self.get_logger().info(f'Warm-up inference: {warm:.1f} ms')
        elif self.source == 'topic':
            self.create_subscription(Image, self.input_image_topic, self._image_cb,
                                     qos_profile_sensor_data)
            if self.input_camera_info_topic:
                self.create_subscription(CameraInfo, self.input_camera_info_topic,
                                         self._info_cb, qos_profile_sensor_data)
        else:
            raise ValueError(f"source must be 'webcam' or 'topic', got {self.source!r}")

        self._running = True
        self._stats = {'n': 0, 'infer_ms': 0.0, 't0': time.monotonic()}
        self._worker = threading.Thread(target=self._process_loop, name='depth_worker',
                                        daemon=True)
        self._worker.start()

    # ------------------------------------------------------------------ input
    def _image_cb(self, msg: Image):
        with self._lock:
            self._latest_msg = msg  # drop older frames if inference is slower than the input
            self._lock.notify_all()

    def _info_cb(self, msg: CameraInfo):
        if self._input_info is None:
            self._input_info = msg

    def _next_frame(self, last_seq):
        if self.camera is not None:
            res = self.camera.wait_for_frame(last_seq, timeout=1.0)
            if res is None:
                return None
            frame, stamp, seq = res
            return frame, stamp, seq
        with self._lock:
            if not self._lock.wait_for(lambda: self._latest_msg is not None, timeout=1.0):
                return None
            msg, self._latest_msg = self._latest_msg, None
        try:
            return image_msg_to_bgr(msg), msg.header.stamp, last_seq + 1
        except ValueError as e:
            self.get_logger().error(str(e), throttle_duration_sec=5.0)
            return None

    # ------------------------------------------------------------ intrinsics
    def _load_calibration_file(self) -> Optional[CameraIntrinsics]:
        if not self.camera_info_file:
            return None
        with open(self.camera_info_file, 'r') as f:
            intr = intrinsics_from_calibration(yaml.safe_load(f))
        self.get_logger().info(f'Loaded calibration {self.camera_info_file} '
                               f'({intr.width}x{intr.height})')
        return intr

    def _resolve_intrinsics(self, width: int, height: int) -> CameraIntrinsics:
        if self._calibration is not None:
            return self._calibration.scaled(width, height)
        if self._input_info is not None:
            k = self._input_info.k
            intr = CameraIntrinsics(self._input_info.width, self._input_info.height,
                                    k[0], k[4], k[2], k[5],
                                    self._input_info.distortion_model or 'plumb_bob',
                                    list(self._input_info.d))
            return intr.scaled(width, height)
        if self.fx > 0.0:
            fy = self.fy if self.fy > 0.0 else self.fx
            cx = self.cx if self.cx > 0.0 else (width - 1) / 2.0
            cy = self.cy if self.cy > 0.0 else (height - 1) / 2.0
            return CameraIntrinsics(width, height, self.fx, fy, cx, cy, 'plumb_bob', [0.0] * 5)
        self.get_logger().warn(
            f'No calibration given, estimating intrinsics from hfov_deg={self.hfov_deg}. '
            'Metric accuracy of 3D positions/velocities depends on this; calibrate the camera '
            '(ros2 run camera_calibration cameracalibrator) and set camera_info_file.')
        return intrinsics_from_fov(width, height, self.hfov_deg)

    def _setup_geometry(self, width: int, height: int):
        if self.source == 'topic' and self.input_camera_info_topic and self._input_info is None \
                and self._calibration is None:
            return False  # wait for the input camera_info
        raw = self._resolve_intrinsics(width, height)
        self._raw_intrinsics = raw
        if self.rectify and raw.has_distortion():
            k = np.array(raw.k, dtype=np.float64).reshape(3, 3)
            d = np.array(raw.distortion, dtype=np.float64)
            if raw.distortion_model == 'equidistant':
                new_k = cv2.fisheye.estimateNewCameraMatrixForUndistortRectify(
                    k, d[:4], (width, height), np.eye(3), balance=0.0)
                self._maps = cv2.fisheye.initUndistortRectifyMap(
                    k, d[:4], np.eye(3), new_k, (width, height), cv2.CV_16SC2)
            else:
                new_k, _ = cv2.getOptimalNewCameraMatrix(k, d, (width, height), 0.0)
                self._maps = cv2.initUndistortRectifyMap(
                    k, d, None, new_k, (width, height), cv2.CV_16SC2)
            self._out_intrinsics = CameraIntrinsics(
                width, height, new_k[0, 0], new_k[1, 1], new_k[0, 2], new_k[1, 2],
                'plumb_bob', [0.0] * 5)
            self.get_logger().info('Rectifying input images (distortion removed)')
        else:
            # No distortion: publish as-is. rectify=false: pass the distortion through unchanged.
            self._out_intrinsics = raw.undistorted() if self.rectify else raw
        o = self._out_intrinsics
        self.get_logger().info(f'Published intrinsics: {o.width}x{o.height} fx={o.fx:.1f} '
                               f'fy={o.fy:.1f} cx={o.cx:.1f} cy={o.cy:.1f}')
        return True

    # ------------------------------------------------------------ processing
    def _process_loop(self):
        seq = 0
        min_period = 1.0 / self.max_rate_hz if self.max_rate_hz > 0.0 else 0.0
        last_t = 0.0
        while self._running and rclpy.ok():
            res = self._next_frame(seq)
            if res is None:
                continue
            frame, stamp, seq = res
            now = time.monotonic()
            if min_period and now - last_t < min_period:
                continue
            last_t = now
            try:
                self._process(frame, stamp)
            except Exception as e:  # keep the node alive, log the reason
                self.get_logger().error(f'processing failed: {e}', throttle_duration_sec=5.0)

    def _process(self, frame: np.ndarray, stamp):
        h, w = frame.shape[:2]
        if self._out_intrinsics is None or (self._out_intrinsics.width, self._out_intrinsics.height) != (w, h):
            if not self._setup_geometry(w, h):
                return
        if self._maps is not None:
            frame = cv2.remap(frame, self._maps[0], self._maps[1], cv2.INTER_LINEAR)

        t0 = time.perf_counter()
        depth_m = self.estimator.predict(frame)
        infer_ms = (time.perf_counter() - t0) * 1000.0
        depth_mm = depth_m_to_mm_u16(depth_m, self.min_depth, self.max_depth, self.depth_scale)

        header = Header(stamp=stamp, frame_id=self.frame_id)
        self.info_pub.publish(make_camera_info(self._out_intrinsics, header))
        self.color_pub.publish(numpy_to_image_msg(frame, 'bgr8', header))
        self.depth_pub.publish(numpy_to_image_msg(depth_mm, '16UC1', header))
        if self.colormap_pub is not None and self.colormap_pub.get_subscription_count() > 0:
            self.colormap_pub.publish(
                numpy_to_image_msg(colorize_depth(depth_mm), 'bgr8', header))
        if self.publish_pointcloud:
            want_rgb = self.cloud_pub.get_subscription_count() > 0
            want_xyz = self.cloud_xyz_pub.get_subscription_count() > 0
            if want_rgb or want_xyz:
                xyz, rgb = depth_to_colored_points(depth_mm, frame, self._out_intrinsics,
                                                   self.pointcloud_stride)
                if want_rgb:
                    self.cloud_pub.publish(make_pointcloud(xyz, header, rgb))
                if want_xyz:
                    self.cloud_xyz_pub.publish(make_pointcloud(xyz, header))

        s = self._stats
        s['n'] += 1
        s['infer_ms'] += infer_ms
        elapsed = time.monotonic() - s['t0']
        if elapsed >= 5.0:
            self.get_logger().info(f"{s['n'] / elapsed:.1f} Hz, inference "
                                   f"{s['infer_ms'] / s['n']:.1f} ms/frame")
            s.update(n=0, infer_ms=0.0, t0=time.monotonic())

    def destroy_node(self):
        self._running = False
        if self.camera is not None:
            self.camera.close()
        self._worker.join(timeout=2.0)
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = MonocularDepthNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
