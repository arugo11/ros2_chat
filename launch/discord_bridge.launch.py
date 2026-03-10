"""Launch ros2_chat bridge with lifecycle autostart."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    """Generate launch description for the Discord bridge."""
    params_default = PathJoinSubstitution(
        [FindPackageShare('ros2_chat'), 'config', 'params.yaml']
    )

    params_file_arg = DeclareLaunchArgument(
        'params_file',
        default_value=params_default,
        description='Path to ROS parameter file',
    )

    params_file = LaunchConfiguration('params_file')

    bridge_node = Node(
        package='ros2_chat',
        executable='chat_bridge_node',
        name='chat_bridge',
        namespace='',
        output='screen',
        emulate_tty=True,
        parameters=[params_file],
    )
    return LaunchDescription([params_file_arg, bridge_node])
