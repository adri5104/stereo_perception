# monocular_depth: run the pipeline with a single webcam

`monocular_depth` replaces the stereo camera. It reads a webcam (or any `sensor_msgs/Image`
topic) and predicts **metric** depth with
[Depth Anything V2 Metric](https://github.com/DepthAnything/Depth-Anything-V2) on the GPU
(PyTorch, fp16). It publishes the same message types the Multisense driver does:

| Topic (default)          | Type                     | Content                                    |
|--------------------------|--------------------------|--------------------------------------------|
| `/webcam/image_color`    | `sensor_msgs/Image`      | `bgr8`, rectified if a calibration is set  |
| `/webcam/depth`          | `sensor_msgs/Image`      | `16UC1`, millimeters, `0` = invalid        |
| `/webcam/camera_info`    | `sensor_msgs/CameraInfo` | pinhole intrinsics of the published images |
| `/webcam/depth_colormap` | `sensor_msgs/Image`      | debug visualization (only if subscribed)   |
| `/webcam/points`         | `sensor_msgs/PointCloud2`| colored 3D points x,y,z,rgb (if subscribed)|
| `/webcam/points_xyz`     | `sensor_msgs/PointCloud2`| same points, x,y,z only (if subscribed)    |

All outputs carry the **capture** timestamp and the same `frame_id`. That way the
`ApproximateTime` synchronizers in `visual_odometry` and `kalman_filter` match them exactly,
even though inference adds latency.

## Quick start

```bash
docker/monocular_depth/scripts/build_docker.sh          # ~10 min, downloads torch + model weights
docker/perception_pipeline/scripts/build_docker.sh      # if not built yet (slow, OpenCV+CUDA)
docker/criticallity_pipeline/scripts/build_docker.sh

mkdir -p /tmp/stereo_perception_ttc_logs                # TTC CSV output (TTC_LOG_DIR to change)
VIDEO_DEVICE=/dev/video0 docker compose -f docker/docker-compose-webcam.yml up
```

Then open Foxglove at `ws://localhost:8765`.

To run only the depth node:

```bash
VIDEO_DEVICE=/dev/video0 docker/monocular_depth/scripts/run_docker.sh \
    ros2 launch monocular_depth monocular_depth_container.launch.py
```

## Configuration

Everything is set in `config/webcam/monocular_depth_params.yaml`, which is mounted to
`/home/ubuntu/config`. The most important parameters:

- `model_id`: `...-Metric-Indoor-Small-hf` (rooms, up to ~20 m) or `...-Metric-Outdoor-Small-hf`
  (streets, up to ~80 m). Both are baked into the image. Base/Large variants are more accurate
  but slower. To bake them in too, rebuild with `--build-arg MODELS="..."`.
- `input_size`: the shorter image side fed to the network. 518 is the training size. Lower it
  (e.g. 364) for more FPS.
- `min_depth` / `max_depth`: pixels outside this range are published as 0 (invalid).
- `depth_scale`: a global factor, in case the metric scale is consistently off for your scene.
- **Intrinsics:** they matter for metric 3D positions and velocities. Priority order:
  1. `camera_info_file`: a ROS calibration YAML.
  2. Explicit `fx`/`fy`/`cx`/`cy`.
  3. An estimate from `hfov_deg`.

  To calibrate once with a checkerboard (for example with the `camera_calibration` package),
  copy the resulting `ost.yaml` into the config dir and set
  `camera_info_file: /home/ubuntu/config/ost.yaml`. With `rectify: true`, images are undistorted
  before inference. Calibrations taken at another resolution are rescaled automatically.
- `source: topic` + `input_image_topic`: runs on recorded data (e.g. an MCAP) instead of a
  webcam. Set `input_camera_info_topic` to reuse the recorded intrinsics.

## Limitations

- Monocular depth is learned, not measured. Expect errors of roughly 5–15 % of the distance, and
  some frame-to-frame flicker. The webcam perception config therefore uses a higher
  `sigma2_depth_measurement` and short depth ranges.
- No ego vehicle data: TTC treats the camera as static unless something publishes
  `/stereo_perception/ego_twist`.
- The metric checkpoints on Hugging Face don't state a license. The base Depth Anything V2 Small
  is Apache-2.0. Check the license before any non-research use.

## Tests

```bash
docker run --rm --entrypoint bash <image> -c \
  "source /opt/ros/humble/setup.bash && cd /home/ubuntu/ros2_ws/src/monocular_depth && python3 -m pytest -q test"
```
