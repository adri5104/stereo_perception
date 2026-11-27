@AGENTS.md

<!-- Claude Code-specific notes go below. Shared agent guidance lives in AGENTS.md. -->

## Claude Code notes

- ROS 2 isn't installed on the host. To compile-check changes, build inside the matching Docker
  image instead of trying `colcon` locally, e.g.
  `docker run --rm --gpus all -v $PWD/src:/home/ubuntu/ros2_ws/src <image> bash -c "source /opt/ros/humble/setup.bash && colcon build --packages-up-to <pkg> --cmake-args -DCMAKE_CUDA_ARCHITECTURES=86"`.
- Building the perception image from scratch takes a long time (OpenCV+CUDA). Ask before kicking
  off a full `build_docker.sh` for `perception_pipeline`.
