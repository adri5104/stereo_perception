#!/bin/bash
# Usage: run_docker.sh [command...]   (default: interactive bash)
#   VIDEO_DEVICE=/dev/video2 CONFIG=webcam docker/monocular_depth/scripts/run_docker.sh \
#     ros2 launch monocular_depth monocular_depth_container.launch.py
PARENT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )"/../../.. &> /dev/null && pwd )"
GITNAME="gitlab.lrz.de:5005/teleoperiertes_fahren/research_brecht/stereo_perception"
NAME="monocular_depth"
TAG="1.0.0"
VIDEO_DEVICE="${VIDEO_DEVICE:-/dev/video0}"
CONFIG="${CONFIG:-webcam}"

docker run -it --rm \
    --name $NAME \
    --gpus all \
    --device $VIDEO_DEVICE:$VIDEO_DEVICE \
    --group-add video \
    -v /dev/shm:/dev/shm \
    -v $PARENT_DIR/docker/$NAME/config/$CONFIG:/home/ubuntu/config \
    --network host \
    --ipc=host \
    -e ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0} \
    $GITNAME/$NAME:$TAG \
    "${@:-bash}"
