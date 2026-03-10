"""Lifecycle ROS2 node bridging topics and services to the local Chat SDK sidecar."""

from __future__ import annotations

import json
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
from typing import Any, Optional

import rclpy
from rclpy.lifecycle import LifecycleState
from rclpy.lifecycle import TransitionCallbackReturn
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy
from rclpy.qos import QoSProfile
from rclpy.qos import ReliabilityPolicy

from ros2_chat.sidecar_client import ChatSidecarClient
from ros2_chat.sidecar_client import SidecarClientError
from ros2_chat.sidecar_client import SidecarHealth
from ros2_chat.utils import load_env_file
from ros2_chat.utils import merge_environment
from ros2_chat.utils import resolve_env_file
from ros2_chat.utils import resolve_sidecar_root
from ros2_chat_interfaces.msg import ChatAttachment
from ros2_chat_interfaces.msg import ChatBridgeStatus
from ros2_chat_interfaces.msg import ChatMessage
from ros2_chat_interfaces.srv import CreateThread
from ros2_chat_interfaces.srv import SendMessage


STARTUP_TIMEOUT_SEC = 30.0
EVENT_FLUSH_PERIOD_SEC = 0.05


class ChatBridgeNode(Node):
    """Expose ROS2-native APIs for the local Chat SDK sidecar."""

    def __init__(self) -> None:
        super().__init__('chat_bridge')
        self._incoming_publisher = None
        self._status_publisher = None
        self._send_service = None
        self._create_thread_service = None
        self._flush_timer = None
        self._health_timer = None

        self._event_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._stream_thread: Optional[threading.Thread] = None
        self._stream_stop_event = threading.Event()
        self._last_event_id: str | None = None
        self._last_health: Optional[SidecarHealth] = None

        self._sidecar_process: Optional[subprocess.Popen[str]] = None
        self._stdout_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None

        self._client: Optional[ChatSidecarClient] = None
        self._last_status = (
            ChatBridgeStatus.STOPPED,
            (),
            'unknown',
            False,
            False,
            'Bridge not configured',
        )

        self._sidecar_host = '127.0.0.1'
        self._sidecar_port = 8085
        self._gateway_duration_sec = 540
        self._status_poll_interval_sec = 5.0
        self._bot_username = 'ros2-chat-bot'
        self._enabled_adapters: list[str] = ['discord']
        self._manage_sidecar = True
        self._sidecar_root: Optional[Path] = None
        self._dotenv_path: Optional[Path] = None
        self._sidecar_env: dict[str, str] = {}

    def on_configure(self, state: LifecycleState) -> TransitionCallbackReturn:
        """Declare parameters and initialize publishers."""
        try:
            self._declare_parameters_once()
            self._load_parameters()
            self._sidecar_root = resolve_sidecar_root()
            self._dotenv_path = resolve_env_file()
            self._sidecar_env = load_env_file(self._dotenv_path)
            self._client = ChatSidecarClient(self._sidecar_host, self._sidecar_port)
        except Exception as exc:
            self.get_logger().error(f'Failed to configure chat bridge: {exc}')
            return TransitionCallbackReturn.FAILURE

        incoming_qos = QoSProfile(
            depth=50,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE,
        )
        status_qos = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )

        if self._incoming_publisher is None:
            self._incoming_publisher = self.create_publisher(
                ChatMessage,
                '~/incoming',
                incoming_qos,
            )
        if self._status_publisher is None:
            self._status_publisher = self.create_publisher(
                ChatBridgeStatus,
                '~/status',
                status_qos,
            )
        del state

        self._last_status = (
            ChatBridgeStatus.STOPPED,
            tuple(self._enabled_adapters),
            'unknown',
            False,
            False,
            'Configured and waiting activation',
        )
        self.get_logger().info('Configured chat_bridge')
        return TransitionCallbackReturn.SUCCESS

    def on_activate(self, state: LifecycleState) -> TransitionCallbackReturn:
        """Start publishers, optional sidecar process, and event consumption."""
        del state

        self._publish_status(
            ChatBridgeStatus.STARTING,
            tuple(self._enabled_adapters),
            'starting',
            False,
            False,
            'Starting chat bridge',
        )

        try:
            if self._manage_sidecar:
                if self._try_reuse_existing_sidecar():
                    self.get_logger().info('Reusing existing sidecar instance')
                else:
                    self._start_sidecar_process()
            self._wait_for_sidecar_ready()
            self._create_runtime_entities()
            self._start_event_stream()
            self._poll_sidecar_health()
        except Exception as exc:
            self.get_logger().error(f'Activation failed: {exc}')
            self._stop_event_stream()
            self._destroy_runtime_entities()
            self._stop_sidecar_process()
            self._publish_status(
                ChatBridgeStatus.ERROR,
                tuple(self._enabled_adapters),
                'error',
                False,
                False,
                f'Activation failed: {exc}',
            )
            return TransitionCallbackReturn.FAILURE

        self.get_logger().info('Activated chat_bridge endpoints')
        return TransitionCallbackReturn.SUCCESS

    def on_deactivate(self, state: LifecycleState) -> TransitionCallbackReturn:
        """Stop event consumption and sidecar process."""
        del state
        self._publish_status(
            ChatBridgeStatus.STOPPED,
            tuple(self._enabled_adapters),
            self._last_status[2],
            False,
            False,
            'Deactivating chat bridge',
        )
        self._stop_event_stream()
        self._destroy_runtime_entities()
        self._stop_sidecar_process()
        self._last_health = None
        return TransitionCallbackReturn.SUCCESS

    def on_cleanup(self, state: LifecycleState) -> TransitionCallbackReturn:
        """Cleanup publishers and subprocess resources."""
        del state
        self._stop_event_stream()
        self._destroy_runtime_entities()
        self._stop_sidecar_process()
        if self._incoming_publisher is not None:
            self.destroy_publisher(self._incoming_publisher)
            self._incoming_publisher = None
        if self._status_publisher is not None:
            self.destroy_publisher(self._status_publisher)
            self._status_publisher = None
        return TransitionCallbackReturn.SUCCESS

    def on_shutdown(self, state: LifecycleState) -> TransitionCallbackReturn:
        """Ensure subprocess and threads are stopped."""
        del state
        self._stop_event_stream()
        self._destroy_runtime_entities()
        self._stop_sidecar_process()
        return TransitionCallbackReturn.SUCCESS

    def destroy_node(self) -> bool:
        self.on_shutdown(LifecycleState(label='shutdown', state_id=0))
        self.on_cleanup(LifecycleState(label='cleanup', state_id=0))
        return super().destroy_node()

    def _declare_parameters_once(self) -> None:
        defaults = [
            ('sidecar_host', self._sidecar_host),
            ('sidecar_port', self._sidecar_port),
            ('gateway_duration_sec', self._gateway_duration_sec),
            ('status_poll_interval_sec', self._status_poll_interval_sec),
            ('bot_username', self._bot_username),
            ('enabled_adapters', self._enabled_adapters),
            ('manage_sidecar', self._manage_sidecar),
        ]
        for name, value in defaults:
            if not self.has_parameter(name):
                self.declare_parameter(name, value)

    def _load_parameters(self) -> None:
        self._sidecar_host = str(self.get_parameter('sidecar_host').value)
        self._sidecar_port = int(self.get_parameter('sidecar_port').value)
        self._gateway_duration_sec = int(self.get_parameter('gateway_duration_sec').value)
        self._status_poll_interval_sec = float(
            self.get_parameter('status_poll_interval_sec').value
        )
        self._bot_username = str(self.get_parameter('bot_username').value)
        self._enabled_adapters = list(self.get_parameter('enabled_adapters').value)
        self._manage_sidecar = bool(self.get_parameter('manage_sidecar').value)

    def _create_runtime_entities(self) -> None:
        if self._send_service is None:
            self._send_service = self.create_service(
                SendMessage,
                '~/send_message',
                self._handle_send_message,
            )
        if self._create_thread_service is None:
            self._create_thread_service = self.create_service(
                CreateThread,
                '~/create_thread',
                self._handle_create_thread,
            )
        if self._flush_timer is None:
            self._flush_timer = self.create_timer(EVENT_FLUSH_PERIOD_SEC, self._flush_event_queue)
        if self._health_timer is None:
            self._health_timer = self.create_timer(
                self._status_poll_interval_sec,
                self._poll_sidecar_health,
            )

    def _destroy_runtime_entities(self) -> None:
        if self._send_service is not None:
            self.destroy_service(self._send_service)
            self._send_service = None
        if self._create_thread_service is not None:
            self.destroy_service(self._create_thread_service)
            self._create_thread_service = None
        if self._flush_timer is not None:
            self.destroy_timer(self._flush_timer)
            self._flush_timer = None
        if self._health_timer is not None:
            self.destroy_timer(self._health_timer)
            self._health_timer = None

    def _handle_send_message(
        self,
        request: SendMessage.Request,
        response: SendMessage.Response,
    ) -> SendMessage.Response:
        if self._client is None:
            response.success = False
            response.error_message = 'Sidecar client not configured'
            return response

        try:
            result = self._client.send_message(
                target_type=request.target.target_type,
                adapter_name=request.target.adapter_name,
                target_id=request.target.target_id,
                text=request.text,
            )
        except SidecarClientError as exc:
            response.success = False
            response.error_message = str(exc)
            return response

        response.success = result.success
        response.adapter_name = result.adapter_name
        response.thread_id = result.thread_id
        response.channel_id = result.channel_id
        response.message_id = result.message_id
        response.error_message = result.error_message
        return response

    def _handle_create_thread(
        self,
        request: CreateThread.Request,
        response: CreateThread.Response,
    ) -> CreateThread.Response:
        if self._client is None:
            response.success = False
            response.error_message = 'Sidecar client not configured'
            return response

        try:
            result = self._client.create_thread(
                parent_target_type=request.parent_target.target_type,
                adapter_name=request.parent_target.adapter_name,
                parent_target_id=request.parent_target.target_id,
                thread_title=request.thread_title,
                initial_text=request.initial_text,
                subscribe=request.subscribe,
            )
        except SidecarClientError as exc:
            response.success = False
            response.error_message = str(exc)
            return response

        response.success = result.success
        response.adapter_name = result.adapter_name
        response.thread_id = result.thread_id
        response.channel_id = result.channel_id
        response.message_id = result.message_id
        response.error_message = result.error_message
        return response

    def _wait_for_sidecar_ready(self) -> None:
        deadline = time.monotonic() + STARTUP_TIMEOUT_SEC
        last_error = 'unknown startup error'
        while time.monotonic() < deadline:
            if self._sidecar_process is not None and self._sidecar_process.poll() is not None:
                raise RuntimeError(
                    f'Sidecar exited with code {self._sidecar_process.returncode}'
                )
            try:
                assert self._client is not None
                health = self._client.health()
                self._last_health = health
                self._publish_status_from_health(health)
                return
            except SidecarClientError as exc:
                last_error = str(exc)
                time.sleep(0.5)
        raise RuntimeError(last_error)

    def _start_event_stream(self) -> None:
        if self._stream_thread is not None and self._stream_thread.is_alive():
            return
        self._stream_stop_event.clear()
        self._stream_thread = threading.Thread(
            target=self._event_stream_worker,
            name='chat_sidecar_stream',
            daemon=True,
        )
        self._stream_thread.start()

    def _stop_event_stream(self) -> None:
        self._stream_stop_event.set()
        if self._stream_thread is not None:
            self._stream_thread.join(timeout=5.0)
            self._stream_thread = None

    def _event_stream_worker(self) -> None:
        reconnect_delay = 0.5
        while not self._stream_stop_event.is_set():
            try:
                assert self._client is not None
                for event in self._client.iter_events(
                    last_event_id=self._last_event_id,
                    stop_checker=self._stream_stop_event.is_set,
                ):
                    if self._stream_stop_event.is_set():
                        return
                    event_id = event.get('id')
                    if isinstance(event_id, str):
                        self._last_event_id = event_id
                    self._event_queue.put(event)
                reconnect_delay = 0.5
            except SidecarClientError as exc:
                self.get_logger().warn(f'Event stream reconnecting after error: {exc}')
                self._publish_status(
                    ChatBridgeStatus.DEGRADED,
                    tuple(self._enabled_adapters),
                    self._last_status[2],
                    False,
                    self._last_status[4],
                    f'Event stream disconnected: {exc}',
                )
            except Exception as exc:  # pragma: no cover - defensive path
                self.get_logger().error(f'Unexpected event stream error: {exc}')
            self._stream_stop_event.wait(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2.0, 5.0)

    def _flush_event_queue(self) -> None:
        if self._incoming_publisher is None:
            return
        while True:
            try:
                event = self._event_queue.get_nowait()
            except queue.Empty:
                return
            msg = self._message_from_event(event)
            if msg is not None:
                self._incoming_publisher.publish(msg)

    def _message_from_event(self, event: dict[str, Any]) -> ChatMessage | None:
        if event.get('type') != 'message':
            return None

        msg = ChatMessage()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.adapter_name = str(event.get('adapter_name', ''))
        msg.thread_id = str(event.get('thread_id', ''))
        msg.channel_id = str(event.get('channel_id', ''))
        msg.message_id = str(event.get('message_id', ''))
        msg.user_id = str(event.get('user_id', ''))
        msg.user_name = str(event.get('user_name', ''))
        msg.is_dm = bool(event.get('is_dm', False))
        msg.is_mention = bool(event.get('is_mention', False))
        msg.text = str(event.get('text', ''))
        msg.raw_event_json = json.dumps(event, ensure_ascii=True, sort_keys=True)

        attachments: list[ChatAttachment] = []
        for raw_attachment in event.get('attachments', []):
            if not isinstance(raw_attachment, dict):
                continue
            attachment = ChatAttachment()
            attachment.filename = str(raw_attachment.get('filename', ''))
            attachment.url = str(raw_attachment.get('url', ''))
            attachment.content_type = str(raw_attachment.get('content_type', ''))
            attachment.size_bytes = int(raw_attachment.get('size_bytes', 0))
            attachments.append(attachment)
        msg.attachments = attachments
        return msg

    def _poll_sidecar_health(self) -> None:
        if self._client is None:
            return
        try:
            health = self._client.health()
            self._last_health = health
            self._publish_status_from_health(health)
        except SidecarClientError as exc:
            if self._sidecar_process is not None and self._sidecar_process.poll() is not None:
                message = (
                    f'Sidecar exited with code {self._sidecar_process.returncode}: {exc}'
                )
                status = ChatBridgeStatus.ERROR
            else:
                message = f'Sidecar health unavailable: {exc}'
                status = ChatBridgeStatus.DEGRADED
            self._publish_status(
                status,
                tuple(self._enabled_adapters),
                self._last_status[2],
                False,
                False,
                message,
            )

    def _publish_status_from_health(self, health: SidecarHealth) -> None:
        if health.status == 'ready':
            status_code = ChatBridgeStatus.READY
        elif health.status == 'starting':
            status_code = ChatBridgeStatus.STARTING
        elif health.status == 'degraded':
            status_code = ChatBridgeStatus.DEGRADED
        else:
            status_code = ChatBridgeStatus.ERROR

        self._publish_status(
            status_code,
            health.active_adapters,
            health.state_backend,
            health.sidecar_reachable,
            health.gateway_connected,
            health.message,
        )

    def _publish_status(
        self,
        status: int,
        active_adapters: tuple[str, ...],
        state_backend: str,
        sidecar_reachable: bool,
        gateway_connected: bool,
        message: str,
    ) -> None:
        self._last_status = (
            status,
            tuple(active_adapters),
            state_backend,
            sidecar_reachable,
            gateway_connected,
            message,
        )

        if self._status_publisher is None:
            return

        status_msg = ChatBridgeStatus()
        status_msg.header.stamp = self.get_clock().now().to_msg()
        status_msg.status = status
        status_msg.active_adapters = list(active_adapters)
        status_msg.state_backend = state_backend
        status_msg.sidecar_reachable = sidecar_reachable
        status_msg.gateway_connected = gateway_connected
        status_msg.message = message
        self._status_publisher.publish(status_msg)

    def _start_sidecar_process(self) -> None:
        if self._sidecar_root is None:
            raise RuntimeError('Sidecar root is unavailable')
        if self._sidecar_process is not None and self._sidecar_process.poll() is None:
            return

        command = self._resolve_sidecar_command(self._sidecar_root)
        environment = merge_environment(
            [
                self._sidecar_env,
                self._build_sidecar_runtime_env(),
            ]
        )
        self.get_logger().info(f'Starting sidecar with command: {command}')

        self._sidecar_process = subprocess.Popen(
            command,
            cwd=str(self._sidecar_root),
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        self._stdout_thread = threading.Thread(
            target=self._relay_stream,
            args=(self._sidecar_process.stdout, 'stdout'),
            daemon=True,
        )
        self._stderr_thread = threading.Thread(
            target=self._relay_stream,
            args=(self._sidecar_process.stderr, 'stderr'),
            daemon=True,
        )
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _try_reuse_existing_sidecar(self) -> bool:
        if self._client is None:
            return False
        try:
            health = self._client.health()
        except SidecarClientError:
            return False
        self._last_health = health
        self._publish_status_from_health(health)
        return True

    def _build_sidecar_runtime_env(self) -> dict[str, str]:
        runtime: dict[str, str] = {
            'ROS2_CHAT_HTTP_HOST': self._sidecar_host,
            'ROS2_CHAT_HTTP_PORT': str(self._sidecar_port),
            'ROS2_CHAT_GATEWAY_DURATION_SEC': str(self._gateway_duration_sec),
            'ROS2_CHAT_BOT_USERNAME': self._bot_username,
            'ROS2_CHAT_ENABLED_ADAPTERS': ','.join(self._enabled_adapters),
        }
        if self._dotenv_path is not None:
            runtime['ROS2_CHAT_ENV_FILE'] = str(self._dotenv_path)
        return runtime

    def _resolve_sidecar_command(self, sidecar_root: Path) -> list[str]:
        dist_entry = sidecar_root / 'dist' / 'server.js'
        node_executable = shutil.which('node')
        if dist_entry.is_file() and node_executable:
            return [node_executable, str(dist_entry)]

        bundled_node = self._find_bundled_node(sidecar_root)
        if dist_entry.is_file() and bundled_node is not None:
            return [str(bundled_node), str(dist_entry)]

        pnpm_executable = shutil.which('pnpm')
        source_entry = sidecar_root / 'src' / 'server.ts'
        if pnpm_executable and source_entry.is_file():
            return [pnpm_executable, 'exec', 'tsx', 'src/server.ts']

        raise RuntimeError(
            'Sidecar runtime not found. Run scripts/bootstrap_sidecar.sh and ensure Node.js 20+ is installed.'
        )

    def _find_bundled_node(self, sidecar_root: Path) -> Path | None:
        tools_root = sidecar_root.parent / '.tools'
        if not tools_root.is_dir():
            return None

        for candidate in sorted(tools_root.glob('node-*/bin/node'), reverse=True):
            if candidate.is_file() and candidate.stat().st_mode & 0o111:
                return candidate
        return None

    def _relay_stream(self, stream, label: str) -> None:
        if stream is None:
            return
        for line in iter(stream.readline, ''):
            text = line.rstrip()
            if not text:
                continue
            self.get_logger().info(f'[sidecar {label}] {text}')
        stream.close()

    def _stop_sidecar_process(self) -> None:
        process = self._sidecar_process
        self._sidecar_process = None
        if process is None:
            return

        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5.0)

        for worker in (self._stdout_thread, self._stderr_thread):
            if worker is not None:
                worker.join(timeout=2.0)
        self._stdout_thread = None
        self._stderr_thread = None


def main(args: list[str] | None = None) -> None:
    rclpy.init(args=args)
    node = ChatBridgeNode()
    try:
        configure_result = node.on_configure(LifecycleState(label='unconfigured', state_id=1))
        if configure_result != TransitionCallbackReturn.SUCCESS:
            raise RuntimeError(f'chat_bridge configure failed: {configure_result}')
        activate_result = node.on_activate(LifecycleState(label='inactive', state_id=2))
        if activate_result != TransitionCallbackReturn.SUCCESS:
            raise RuntimeError(f'chat_bridge activate failed: {activate_result}')
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
