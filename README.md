# Stereo Perception System for Automated Vehicles (README WIP)

This repository contains the full implementation of a stereo-camera-based
perception and criticality assessment system developed as part of a Master’s
thesis at the Chair of Automotive Technology (FTM), TUM. The system is
designed for real-time deployment on the autonomous research vehicle EDGAR,
enabling deterministic environment perception during teleoperation scenarios.


![](./Image.png)


## Project Overview

The system is structured into two main pipelines:

- **Perception Pipeline**: Estimates 3D motion of surrounding objects using stereo
  vision, optical flow, and Kalman filtering.
- **Criticality Pipeline**: Computes risk metrics such as Time-To-Collision (TTC)
  based on object motion and ego vehicle trajectory.

Both pipelines are implemented in **C++** and **ROS 2**, and are fully containerized
via **Docker**. The project includes Dockerfiles, configuration scripts, and
Docker Compose files for simplified deployment.

**No stereo camera?** The optional `monocular_depth` component estimates metric depth from a
single webcam with a neural network (Depth Anything V2 Metric, GPU), so the whole system can
run on a normal PC with a USB webcam. See [Running with a webcam](#running-with-a-webcam-no-stereo-camera).

## Folder Structure

```text
stereo_perception/
├── src/
│   ├── perception_pipeline/           # Depth, flow, Kalman filter, object detection,
│   │                                  # monocular_depth (webcam -> depth, Python/PyTorch)
│   ├── criticallity_pipeline/         # Time-To-Collision (TTC) computation
│   ├── launch_packages/               # ROS 2 launch files for both pipelines
│   └── utils/                         # Bridges, custom messages, conversion tools
│
├── docker/
│   ├── perception_pipeline/           # Dockerfile, config and launch scripts
│   ├── monocular_depth/               # Webcam depth estimation image (+ README)
│   ├── criticallity_pipeline/
│   ├── criticallity_pipeline_autoware/
│   ├── stereo_perception_edgar_bridge/
│   ├── docker-compose-edgar.yml       # Launches full system on EDGAR
│   ├── docker-compose-test.yml        # Launches system for local/test runs
│   ├── docker-compose-webcam.yml      # Launches system with a single webcam
│   └── docker-compose-criticallity-autoware-*.yml # Launches criticallity pipeline with autoware
│
├── rviz_layout.rviz                   # RViz layout configuration
├── foxglove_layout.json               # Foxglove Studio layout configuration
├── Makefile                           # Build and utility commands
├── .env                               # Docker environment variables
└── Doxyfile                           # Doxygen config for documentation
```

## Building and Running

### Pull latest git submodules

```bash
git submodule update --init --recursive
```
### Build Docker Images

Each image has a `scripts/` folder with `build_docker.sh` and `run_docker.sh`
(they can be called from any directory).

To build a specific image (e.g., perception):

    docker/perception_pipeline/scripts/build_docker.sh

To run the corresponding container:

    docker/perception_pipeline/scripts/run_docker.sh

The perception image compiles OpenCV with CUDA from source, so the first build takes about an
hour. The CUDA architecture is set to `sm_86` (RTX 30xx); change it in the Dockerfiles and the
`Makefile` for other GPUs. The GPU containers need the NVIDIA Container Toolkit.

### Full System Launch on EDGAR

Use the provided Docker Compose configuration:

    docker compose -f docker/docker-compose-edgar.yml up

### Local or Test Launch

For local testing:

    docker compose -f docker/docker-compose-test.yml up

### Running with a webcam (no stereo camera)

`monocular_depth` reads a webcam and publishes a color image, a 16-bit depth image in
millimeters and `CameraInfo`, in the same format as the stereo camera. The rest of the
pipeline runs unchanged. It also publishes colored and plain 3D point clouds.

    mkdir -p /tmp/stereo_perception_ttc_logs
    VIDEO_DEVICE=/dev/video0 docker compose -f docker/docker-compose-webcam.yml up

Missing images are built locally on the first run. The "access forbidden" message from the TUM
registry can be ignored. Open Foxglove at `ws://localhost:8765`; the topics are under `/webcam/...`.

To run only the depth estimation:

    docker/monocular_depth/scripts/build_docker.sh
    VIDEO_DEVICE=/dev/video0 docker/monocular_depth/scripts/run_docker.sh \
        ros2 launch monocular_depth monocular_depth_container.launch.py

On an RTX 3060 it runs at the webcam's 20–30 Hz (about 20 ms of GPU time per 640×480 frame).
The configuration is in the `config/webcam/` folders of the `monocular_depth`,
`perception_pipeline` and `criticallity_pipeline` images. Model choice, camera calibration and
limitations are described in [docker/monocular_depth/README.md](docker/monocular_depth/README.md).

## Building from Source (Optional)

ROS 2 Humble, CUDA and OpenCV with CUDA are required, so this is meant to be done inside a
running container (with the repository mounted, the images don't contain the `Makefile`):

1. **Clean the workspace**

   ```bash
   make clean
   ```

1. **Build perception pipeline**

   ```bash
   make sp-perception-pipeline
   ```

1. **Build criticallity pipeline**

   ```bash
   make sp-criticallity-pipeline
   ```


## Visualization

- RViz2: Load `rviz_layout.rviz`
- Foxglove Studio: Load `foxglove_layout.json`

## Documentation

To generate C++ documentation:

```bash
doxygen Doxyfile
```


## Thesis Context

This repository is part of the thesis:

**Stereokamera-basierte Umfeldwahrnehmung für automatisierte Fahrzeuge**  
Technische Universität München Chair of Automotive Technology (FTM)  
Supervisor: David Brecht, M.Sc., Prof. Dr.-Ing. Markus Lienkamp 
Duration: 01.12.2024 – 01.06.2025  
