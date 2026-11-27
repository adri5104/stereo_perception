"""numpy <-> sensor_msgs conversions without cv_bridge.

cv_bridge is compiled against the system numpy 1.x; avoiding it keeps the pip-installed
torch/transformers stack independent of the ROS Python bindings.
"""

import array

import numpy as np
from sensor_msgs.msg import CameraInfo, Image, PointCloud2, PointField
from std_msgs.msg import Header

from monocular_depth.depth_utils import CameraIntrinsics

_ENCODINGS = {
    # encoding: (dtype, channels)
    'bgr8': (np.uint8, 3),
    'rgb8': (np.uint8, 3),
    'bgra8': (np.uint8, 4),
    'rgba8': (np.uint8, 4),
    'mono8': (np.uint8, 1),
    '8UC1': (np.uint8, 1),
    '8UC3': (np.uint8, 3),
    '16UC1': (np.uint16, 1),
    'mono16': (np.uint16, 1),
    '32FC1': (np.float32, 1),
}


def numpy_to_image_msg(img: np.ndarray, encoding: str, header: Header) -> Image:
    if encoding not in _ENCODINGS:
        raise ValueError(f'unsupported encoding {encoding}')
    img = np.ascontiguousarray(img)
    msg = Image()
    msg.header = header
    msg.height, msg.width = int(img.shape[0]), int(img.shape[1])
    msg.encoding = encoding
    msg.is_bigendian = 0
    msg.step = int(img.strides[0])
    # array.array is the fast path of the generated setter (a bytes object is checked per element)
    msg.data = array.array('B', img.tobytes())
    return msg


def image_msg_to_bgr(msg: Image) -> np.ndarray:
    """Convert a color or mono sensor_msgs/Image into a bgr8 numpy array (copy)."""
    if msg.encoding not in _ENCODINGS:
        raise ValueError(f'unsupported encoding {msg.encoding}')
    dtype, ch = _ENCODINGS[msg.encoding]
    if dtype != np.uint8:
        raise ValueError(f'expected an 8-bit color/mono image, got {msg.encoding}')
    buf = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.step)
    img = buf[:, :msg.width * ch].reshape(msg.height, msg.width, ch)
    if msg.encoding in ('rgb8', 'rgba8'):
        return np.ascontiguousarray(img[:, :, 2::-1])
    if ch == 4:
        return np.ascontiguousarray(img[:, :, :3])
    if ch == 1:
        return np.repeat(img, 3, axis=2)
    return img.copy()


def make_pointcloud(xyz: np.ndarray, header: Header, rgb: np.ndarray = None) -> PointCloud2:
    """Unorganized PointCloud2 with fields x, y, z (float32) and, if ``rgb`` is given, a packed
    rgb field (uint32 0x00RRGGBB stored as float32 bits, the PCL convention)."""
    n = int(xyz.shape[0])
    names = ['x', 'y', 'z'] + (['rgb'] if rgb is not None else [])
    buf = np.empty(n, dtype=[('x', '<f4'), ('y', '<f4'), ('z', '<f4')]
                   + ([('rgb', '<u4')] if rgb is not None else []))
    buf['x'], buf['y'], buf['z'] = xyz[:, 0], xyz[:, 1], xyz[:, 2]
    if rgb is not None:
        buf['rgb'] = rgb
    msg = PointCloud2()
    msg.header = header
    msg.height, msg.width = 1, n
    msg.fields = [PointField(name=name, offset=4 * i, datatype=PointField.FLOAT32, count=1)
                  for i, name in enumerate(names)]
    msg.is_bigendian = False
    msg.point_step = 4 * len(names)
    msg.row_step = msg.point_step * n
    msg.is_dense = True
    msg.data = array.array('B', buf.tobytes())
    return msg


def make_camera_info(intr: CameraIntrinsics, header: Header) -> CameraInfo:
    msg = CameraInfo()
    msg.header = header
    msg.width, msg.height = int(intr.width), int(intr.height)
    msg.distortion_model = intr.distortion_model or 'plumb_bob'
    msg.d = [float(v) for v in (intr.distortion or [0.0] * 5)]
    msg.k = [float(v) for v in intr.k]
    msg.r = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    msg.p = [float(v) for v in intr.p]
    return msg
