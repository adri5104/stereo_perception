# AGENTS.md

Guidance for AI coding agents (Claude Code, Codex, Cursor, …) working in this repository.

## What this repo is

A stereo-camera-based perception and criticality assessment system for automated vehicles,
built for a Master's thesis at TUM FTM and deployed on the research vehicle **EDGAR**
(teleoperation scenarios). The thesis PDF is at the repo root.

Stack: **C++17, ROS 2 Humble, CUDA 12.4, OpenCV 4.10 built with CUDA (contrib modules), PCL,
Eigen, Armadillo/mlpack**. Everything is meant to be built and run inside **Docker**.

Two pipelines:

1. **Perception pipeline**: stereo images → dense optical flow (GPU) + depth + visual odometry →
   per-pixel/grid **6D Kalman filter** (3D position + 3D velocity, "6D-Vision") → **DBSCAN
   clustering** (CUDA) into moving objects with bounding boxes.
2. **Criticality pipeline**: clustered objects + ego twist/path → **Time-To-Collision (TTC)** per
   object and min-TTC, also logged to CSV.

Data flow (topic names come from the YAML params, see below):

```
camera (Multisense / Framos / rosbag)
  ├─> optical_flow_computation ──> .../optical_flow ─┐
  ├─> visual_odometry ──────────> .../camera_frame_tf ┼─> kalman_filter ──> .../output_6d
  └─> depth + camera_info ───────────────────────────┘          │
                                                                 v
                                   object_detector (DBSCAN) ──> .../output_clusters
                                                                 │  (stereo_perception_msgs/ClusteredObjectArray)
  EDGAR CAN / trajectory ─> stereo_perception_edgar_bridge ─> /stereo_perception/ego_twist, ego_path
                                                                 v
                                                ttc_calculator ──> /object_ttc, /perception_pipeline/min_ttc
```

## Repository layout

```
src/                                  ROS 2 workspace sources (colcon)
  perception_pipeline/
    optical_flow_computation/         Farneback optical flow on GPU (cv::cuda)
    visual_odometry/                  Ego-motion from color+depth, publishes camera frame TF
    kalman_filter/                    6D Kalman filter (KalmanCore, WorldPoint); library + node
    object_detector/                  DBSCAN clustering (.cu CUDA kernels), WorldEntity, bounding boxes
    camerainfo_publisher/             Re-publishes / syncs image + camera_info (dataset helper)
    stereo_computation/               Stereo disparity node (largely unused)
    monocular_depth/                  Python: webcam -> Depth Anything V2 Metric (PyTorch, GPU) ->
                                      bgr8 + 16UC1 mm depth + camera_info. Own Docker image, NOT
                                      built in the perception image (needs torch)
  criticallity_pipeline/
    ttc_calculator/                   TTC computation + CSV logging
  launch_packages/
    perception_pipeline_launch/       Launch files for the perception pipeline (+ test/tuning launches)
    criticallity_pipeline_launch/     Launch files for the criticality pipeline (+ autoware variants)
  utils/
    stereo_perception_msgs/           Custom msgs: ClusteredObject(Array), BoundingBox
    stereo_perception_edgar_bridge/   EDGAR CAN/trajectory -> ego twist/path (needs tum/tod msgs)
    stereo_perception_autoware_bridge/      Autoware objects -> stereo_perception_msgs
    stereo_perception_autoware_auto_bridge/ Autoware.Auto objects -> stereo_perception_msgs
    edgar_odom_bridge/                Converts accumulated odometry into relative camera transform
    disparity_to_depth/, play_dataset/
    tum_msgs, tod_msgs, autoware_msgs, autoware_auto_msgs   git submodules (message definitions)
docker/
  <image>/Dockerfile                  One image per component (see "Docker images")
  <image>/scripts/build_docker.sh     Build image (run from anywhere; cds to repo root)
  <image>/scripts/run_docker.sh       Run image interactively
  <image>/config/...                  Runtime YAML params, mounted to /home/ubuntu/config
  docker-compose-*.yml                Full-system launch (EDGAR / test / autoware variants)
config/dds/                           CycloneDDS XML profiles (selected via .env `dds=`)
non_ros/                              NOT part of the build: thesis LaTeX, exposé, KITTI→MCAP
                                      scripts, performance/tracing analysis, TTC log analysis (Python)
Makefile                              colcon build shortcuts (run inside the container)
Doxyfile, .gitlab-ci.yml              Doxygen docs -> GitLab Pages (docs/ is gitignored)
rviz_layout.rviz, foxglove_layout.json   Visualization layouts
```

C++ code lives in the namespace `stereo_perception::<pipeline>::<package>` (e.g.
`stereo_perception::perception_pipeline::kalman_filter`). Packages typically split into
`include/<pkg>/` + `src/` (pure logic library) and `nodes/` (ROS 2 node wrapper).

## Setup

```bash
git submodule update --init --recursive
```

`tum_msgs` and `tod_msgs` come from `gitlab.lrz.de` via SSH and require TUM/LRZ access. Without
them only `stereo_perception_edgar_bridge` (and the EDGAR compose setup) cannot build; the
perception and criticality pipelines don't need them.

The host has **no ROS 2 installed**. Don't run `colcon`/`ros2` on the host. Build and run inside
the Docker images (they need an NVIDIA GPU + `nvidia-container-toolkit` for the perception image).

## Build

### Docker images (the normal path)

```bash
docker/perception_pipeline/scripts/build_docker.sh              # CUDA+OpenCV from source: slow (~1h first time)
docker/criticallity_pipeline/scripts/build_docker.sh
docker/criticallity_pipeline_autoware/scripts/build_docker.sh
docker/monocular_depth/scripts/build_docker.sh                  # webcam depth, ~10 min (torch + weights)
docker/stereo_perception_edgar_bridge/scripts/build_docker.sh   # needs tum/tod submodules
```

Images are tagged `gitlab.lrz.de:5005/teleoperiertes_fahren/research_brecht/stereo_perception/<name>:<TAG>`
(the TAG is set in each `build_docker.sh`, and has to match the tag in the compose files).
The build context is the repo root; source is `COPY`'d into `/home/ubuntu/ros2_ws/src`
and built with colcon inside the image, so **source changes need an image rebuild** (or a rebuild
inside a running container, see below).

### colcon inside a container

From the workspace root with `/opt/ros/humble/setup.bash` sourced. The images don't contain the
`Makefile`, so either mount the repo into the container and run `make` from it, or run the
equivalent `colcon` commands directly:

```bash
make clean                              # rm -rf build install log
make sp-perception-pipeline             # colcon --packages-up-to perception_pipeline_launch
make sp-criticallity-pipeline           # colcon --packages-up-to criticallity_pipeline_launch
make sp-criticallity-pipeline-autoware  # + autoware bridges
# single package:
colcon build --symlink-install --packages-select kalman_filter --cmake-args -DCMAKE_CUDA_ARCHITECTURES=86
source install/setup.bash
```

The CUDA architecture is hardcoded to **sm_86** (RTX 30xx / A-series) in the Makefile,
Dockerfiles and `object_detector/CMakeLists.txt`. Other GPUs need those changed.

## Run

All `*_container.launch.py` files read a **hardcoded** YAML path,
`/home/ubuntu/config/<pipeline>_params.yaml`, which is the mounted `docker/<image>/config/<sensor>/`
dir. Every node section in the YAML has a `launch: true|false` flag that turns that node on or off,
plus its `ros__parameters`. To change topics or tuning, edit the YAML. Don't edit the launch file.

```bash
# Whole system, local test (Carnegie/Multisense config, logs TTC to non_ros/ttc_comparison/ttc_logs_sp)
docker compose -f docker/docker-compose-test.yml up
# On EDGAR (uses .env: ROS_Domain_ID=7, dds=<config/dds/*.xml name>)
docker compose -f docker/docker-compose-edgar.yml up
# No stereo camera: webcam -> monocular_depth -> perception -> criticality (see docker/monocular_depth/README.md)
VIDEO_DEVICE=/dev/video0 docker compose -f docker/docker-compose-webcam.yml up
# Single container
docker/perception_pipeline/scripts/run_docker.sh
ros2 launch perception_pipeline_launch perception_pipeline_container.launch.py
```

Sensor configs: `config/carnegie/` (Multisense on EDGAR, the main target), `config/webcam/`
(monocular depth, topics under `/webcam/...`) and `config/framos/`
(Framos depth camera). Input is usually a rosbag/MCAP of recorded drives (`Datasets/` and `*.mcap`
are gitignored and not in the repo). Visualize with Foxglove (`foxglove_bridge`, port 8765,
`foxglove_layout.json`) or RViz2 (`rviz_layout.rviz`).

Note: `run_docker.sh` mounts an EDGAR-specific absolute path
(`/home/edgar/david/adrian-ma/...`) for DDS config. Adjust it on other machines.

## Tests and quality

- **There are almost no automated tests** (no gtest/launch_testing), and CI only builds Doxygen
  docs. Exception: `monocular_depth/test/` (pytest; run inside the monocular_depth image).
  When you change algorithm code, add unit tests (ament_cmake_gtest) for the pure-logic libraries
  (`KalmanCore`, `ObjectDetector`, TTC math), which don't need ROS running.
- There's no clang-format/clang-tidy config yet. Match the surrounding style: 4-space indent,
  Doxygen `/** @brief */` comments on classes/methods, `snake_case_` member variables with a
  trailing underscore, `#ifndef PKG__FILE_HPP_` include guards.
- `#ifdef ROS_VERSION_JAZZY` / `ROS_VERSION_HUMBLE` macros (set in CMake from `$ROS_DISTRO`)
  handle API differences such as `cv_bridge.h` vs `.hpp`. Keep both branches compiling.
- Generate API docs with `doxygen Doxyfile` (output goes to `docs/`).

## Gotchas and conventions

- **"criticallity" is misspelled on purpose.** It's part of package names, image names, paths and
  launch files. Don't "fix" it piecemeal: renaming breaks Docker, compose and launch references.
- `stereo_perception_autoware_bridge/package.xml` depends on `stereo_perception_utils`, a package
  that doesn't exist in the repo.
- `stereo_perception_msgs/ClusteredObjectArray` is the contract between the two pipelines and the
  bridges. Changing it means updating `object_detector`, `ttc_calculator` and all bridges, and
  rebuilding every image.
- Performance matters: the pipeline targets real-time on EDGAR. Keep hot paths on the GPU
  (`cv::cuda`, `.cu` kernels) and avoid per-frame host↔device copies and allocations.
- `non_ros/` holds thesis artifacts and large binary results. Leave them alone unless asked,
  and don't add large binaries (bags, traces, videos) to git.
- Don't commit `build/`, `install/`, `log/`, `docs/`.
