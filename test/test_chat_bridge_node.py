"""Tests for chat_bridge lifecycle behavior."""

from __future__ import annotations

from pathlib import Path
import types

import rclpy
from rclpy.lifecycle import LifecycleState
from rclpy.lifecycle import TransitionCallbackReturn

from ros2_chat.chat_bridge_node import ChatBridgeNode
from ros2_chat.sidecar_client import SidecarHealth
from ros2_chat.sidecar_client import SendMessageResult
from ros2_chat_interfaces.msg import ChatBridgeStatus


class _FakeClient:
    def __init__(self) -> None:
        self.send_calls = []
        self.create_thread_calls = []
        self.health_calls = 0

    def health(self):
        self.health_calls += 1
        return SidecarHealth(
            active_adapters=('discord',),
            gateway_connected=True,
            message='ready',
            sidecar_reachable=True,
            state_backend='memory',
            status='ready',
        )

    def send_message(self, **kwargs):
        self.send_calls.append(kwargs)
        return SendMessageResult(
            adapter_name='discord',
            channel_id='discord:guild:channel',
            message_id='m1',
            success=True,
            thread_id='discord:guild:channel:thread',
        )

    def create_thread(self, **kwargs):
        self.create_thread_calls.append(kwargs)
        return types.SimpleNamespace(
            adapter_name='discord',
            channel_id='discord:guild:channel',
            message_id='m2',
            success=True,
            thread_id='discord:guild:channel:thread-created',
            error_message='',
        )

    def iter_events(self, **kwargs):
        del kwargs
        yield {
            'id': '1',
            'type': 'message',
            'adapter_name': 'discord',
            'thread_id': 'discord:guild:channel:thread',
            'channel_id': 'discord:guild:channel',
            'message_id': 'm1',
            'user_id': 'u1',
            'user_name': 'alice',
            'is_dm': False,
            'is_mention': True,
            'text': 'hello',
            'attachments': [],
        }


def setup_module(module):
    del module
    rclpy.init()


def teardown_module(module):
    del module
    rclpy.shutdown()


def test_chat_bridge_activate_without_managed_sidecar(monkeypatch):
    node = ChatBridgeNode()
    fake_client = _FakeClient()

    monkeypatch.setattr(node, '_start_sidecar_process', lambda: None)
    monkeypatch.setattr(node, '_stop_sidecar_process', lambda: None)
    monkeypatch.setattr(node, '_wait_for_sidecar_ready', lambda: None)

    configure_result = node.on_configure(LifecycleState(label='unconfigured', state_id=1))
    assert configure_result == TransitionCallbackReturn.SUCCESS
    node._client = fake_client
    node._manage_sidecar = False

    activate_result = node.on_activate(LifecycleState(label='inactive', state_id=2))
    assert activate_result == TransitionCallbackReturn.SUCCESS

    response = node._handle_send_message(
        types.SimpleNamespace(
            target=types.SimpleNamespace(
                target_type=1,
                adapter_name='discord',
                target_id='12345',
            ),
            text='ping',
        ),
        types.SimpleNamespace(
            success=False,
            adapter_name='',
            thread_id='',
            channel_id='',
            message_id='',
            error_message='',
        ),
    )
    assert response.success is True
    assert fake_client.send_calls[0]['target_id'] == '12345'

    thread_response = node._handle_create_thread(
        types.SimpleNamespace(
            parent_target=types.SimpleNamespace(
                target_type=1,
                adapter_name='discord',
                target_id='12345',
            ),
            thread_title='reception-session',
            initial_text='hello',
            subscribe=True,
        ),
        types.SimpleNamespace(
            success=False,
            adapter_name='',
            thread_id='',
            channel_id='',
            message_id='',
            error_message='',
        ),
    )
    assert thread_response.success is True
    assert fake_client.create_thread_calls[0]['subscribe'] is True
    assert thread_response.thread_id.endswith(':thread-created')

    node._flush_event_queue()
    assert node._last_status[0] == ChatBridgeStatus.READY

    deactivate_result = node.on_deactivate(LifecycleState(label='active', state_id=3))
    assert deactivate_result == TransitionCallbackReturn.SUCCESS

    cleanup_result = node.on_cleanup(LifecycleState(label='inactive', state_id=2))
    assert cleanup_result == TransitionCallbackReturn.SUCCESS
    node.destroy_node()


def test_resolve_sidecar_command_falls_back_to_bundled_node(monkeypatch, tmp_path: Path):
    node = ChatBridgeNode()
    sidecar_root = tmp_path / 'sidecar'
    dist_root = sidecar_root / 'dist'
    tools_root = tmp_path / '.tools' / 'node-v20.19.5-linux-x64' / 'bin'
    dist_root.mkdir(parents=True)
    tools_root.mkdir(parents=True)
    (dist_root / 'server.js').write_text('console.log("ok")\n', encoding='utf-8')
    bundled_node = tools_root / 'node'
    bundled_node.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    bundled_node.chmod(0o755)

    monkeypatch.setattr('shutil.which', lambda _: None)

    command = node._resolve_sidecar_command(sidecar_root)

    assert command == [str(bundled_node), str(dist_root / 'server.js')]
    node.destroy_node()
