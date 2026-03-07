"""Launch ros2_chat bridge with lifecycle autostart."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.actions import EmitEvent
from launch.actions import RegisterEventHandler
from launch.event_handlers import OnProcessStart
from launch.events.matchers import matches_action
from launch.substitutions import LaunchConfiguration
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import LifecycleNode
from launch_ros.event_handlers import OnStateTransition
from launch_ros.events.lifecycle import ChangeState
from launch_ros.substitutions import FindPackageShare
from lifecycle_msgs.msg import Transition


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

    bridge_node = LifecycleNode(
        package='ros2_chat',
        executable='chat_bridge_node',
        name='chat_bridge',
        namespace='',
        output='screen',
        emulate_tty=True,
        parameters=[params_file],
    )

    configure_bridge = EmitEvent(
        event=ChangeState(
            lifecycle_node_matcher=matches_action(bridge_node),
            transition_id=Transition.TRANSITION_CONFIGURE,
        )
    )
    activate_bridge = EmitEvent(
        event=ChangeState(
            lifecycle_node_matcher=matches_action(bridge_node),
            transition_id=Transition.TRANSITION_ACTIVATE,
        )
    )

    return LaunchDescription(
        [
            params_file_arg,
            bridge_node,
            RegisterEventHandler(
                OnProcessStart(target_action=bridge_node, on_start=[configure_bridge])
            ),
            RegisterEventHandler(
                OnStateTransition(
                    target_lifecycle_node=bridge_node,
                    goal_state='inactive',
                    entities=[activate_bridge],
                )
            ),
        ]
    )
