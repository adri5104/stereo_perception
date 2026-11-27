"""Launch the monocular depth node from the mounted YAML (same convention as the other pipelines).

Override the file with ``params_file:=/path/to/monocular_depth_params.yaml``.
"""

import yaml

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

DEFAULT_CONFIG = '/home/ubuntu/config/monocular_depth_params.yaml'


def _launch_nodes(context):
    with open(LaunchConfiguration('params_file').perform(context), 'r') as f:
        full_config = yaml.safe_load(f) or {}

    def conditional_node(name, package, executable):
        node_config = full_config.get(name, {})
        if not node_config.get('launch', False):
            return None
        return Node(package=package, executable=executable, name=name, output='screen',
                    parameters=[node_config.get('ros__parameters', {})])

    nodes = [
        conditional_node('monocular_depth_node', 'monocular_depth', 'monocular_depth_node'),
        conditional_node('foxglove_bridge_node', 'foxglove_bridge', 'foxglove_bridge'),
    ]
    return [n for n in nodes if n is not None]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('params_file', default_value=DEFAULT_CONFIG),
        OpaqueFunction(function=_launch_nodes),
    ])
