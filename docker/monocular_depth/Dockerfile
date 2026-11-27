# Monocular metric depth estimation (webcam -> color + 16UC1 depth + camera_info).
# Lightweight on purpose: PyTorch wheels ship their own CUDA runtime, so no OpenCV/CUDA build.
FROM ros:humble-ros-base-jammy

ARG USERNAME=ubuntu
ARG USER_UID=1000
ARG USER_GID=$USER_UID
# Weights baked into the image so it also runs offline (e.g. on EDGAR). Space separated list.
ARG MODELS="depth-anything/Depth-Anything-V2-Metric-Indoor-Small-hf depth-anything/Depth-Anything-V2-Metric-Outdoor-Small-hf"

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3-pip \
      python3-pytest \
      python3-colcon-common-extensions \
      ros-humble-rmw-cyclonedds-cpp \
      v4l-utils \
    && rm -rf /var/lib/apt/lists/*

# numpy<2: the ROS Humble Python bindings are built against numpy 1.x
RUN pip3 install --no-cache-dir --index-url https://download.pytorch.org/whl/cu124 torch==2.5.1 \
 && pip3 install --no-cache-dir \
      "numpy<2" \
      transformers==4.46.3 \
      safetensors \
      opencv-python-headless==4.10.0.84

# Live viewing without the perception image (disabled in the compose setup, which has its own)
RUN apt-get update && apt-get install -y --no-install-recommends ros-humble-foxglove-bridge \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid $USER_GID $USERNAME \
 && useradd -s /bin/bash --uid $USER_UID --gid $USER_GID -m $USERNAME \
 && usermod --append --groups video $USERNAME

ENV HF_HOME=/opt/hf_cache
RUN mkdir -p $HF_HOME && for m in $MODELS; do \
      python3 -c "from transformers import AutoModelForDepthEstimation as M; M.from_pretrained('$m')"; \
    done && chown -R $USERNAME:$USERNAME $HF_HOME

USER $USERNAME
WORKDIR /home/ubuntu/ros2_ws
COPY --chown=ubuntu:ubuntu src/perception_pipeline/monocular_depth src/monocular_depth
RUN /bin/bash -c "source /opt/ros/humble/setup.bash && colcon build --symlink-install"

RUN echo "source /opt/ros/humble/setup.bash" >> ~/.bashrc \
 && echo "source /home/ubuntu/ros2_ws/install/setup.bash" >> ~/.bashrc

USER root
RUN printf '#!/bin/bash\nset -e\nsource "/opt/ros/$ROS_DISTRO/setup.bash"\nsource /home/ubuntu/ros2_ws/install/local_setup.bash\nexec "$@"\n' > /ros_entrypoint.sh \
 && chmod +x /ros_entrypoint.sh
USER $USERNAME

ENTRYPOINT ["/ros_entrypoint.sh"]
CMD ["bash"]
