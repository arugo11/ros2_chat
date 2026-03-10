"""Tests for the sidecar HTTP client."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
import json
import threading

from ros2_chat.sidecar_client import ChatSidecarClient


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/healthz':
            body = json.dumps(
                {
                    'status': 'ready',
                    'active_adapters': ['discord'],
                    'state_backend': 'memory',
                    'sidecar_reachable': True,
                    'gateway_connected': True,
                    'message': 'ok',
                }
            ).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == '/api/v1/events':
            body = (
                b'id: 1\n'
                b'data: {"type":"message","adapter_name":"discord","thread_id":"t1",'
                b'"channel_id":"c1","message_id":"m1","user_id":"u1","user_name":"alice",'
                b'"is_dm":false,"is_mention":true,"text":"hello","attachments":[]}\n\n'
            )
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_error(404)

    def do_POST(self):
        if self.path not in {'/api/v1/messages', '/api/v1/threads'}:
            self.send_error(404)
            return
        _ = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        if self.path == '/api/v1/threads':
            body = json.dumps(
                {
                    'success': True,
                    'adapter_name': 'discord',
                    'thread_id': 'discord:guild:channel:thread-created',
                    'channel_id': 'discord:guild:channel',
                    'message_id': 'm-thread',
                    'error_message': '',
                }
            ).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        body = json.dumps(
            {
                'success': True,
                'adapter_name': 'discord',
                'thread_id': 'discord:guild:channel:thread',
                'channel_id': 'discord:guild:channel',
                'message_id': 'm1',
                'error_message': '',
            }
        ).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A003
        del format, args


def test_sidecar_client_health_send_and_events():
    server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    host, port = server.server_address
    client = ChatSidecarClient(host, port)

    health = client.health()
    assert health.status == 'ready'
    assert health.gateway_connected is True

    result = client.send_message(
        target_type=1,
        adapter_name='discord',
        target_id='12345',
        text='hello',
    )
    assert result.success is True
    assert result.thread_id.endswith(':thread')

    thread_result = client.create_thread(
        parent_target_type=1,
        adapter_name='discord',
        parent_target_id='12345',
        thread_title='reception',
        initial_text='hello',
        subscribe=True,
    )
    assert thread_result.success is True
    assert thread_result.thread_id.endswith(':thread-created')

    events = list(client.iter_events())
    assert len(events) == 1
    assert events[0]['text'] == 'hello'

    server.shutdown()
    server.server_close()
