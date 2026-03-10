"""HTTP client for the local Chat SDK sidecar."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Callable, Iterator, Optional
from urllib import error as urllib_error
from urllib import request as urllib_request


DEFAULT_TIMEOUT_SEC = 10.0


class SidecarClientError(RuntimeError):
    """Raised when the sidecar API returns an invalid or failed response."""


@dataclass(frozen=True)
class SidecarHealth:
    """Health snapshot returned by the sidecar."""

    active_adapters: tuple[str, ...]
    gateway_connected: bool
    message: str
    sidecar_reachable: bool
    state_backend: str
    status: str


@dataclass(frozen=True)
class SendMessageResult:
    """Normalized response from the sidecar send API."""

    adapter_name: str
    channel_id: str
    message_id: str
    success: bool
    thread_id: str
    error_message: str = ''


@dataclass(frozen=True)
class CreateThreadResult:
    """Normalized response from the sidecar create-thread API."""

    adapter_name: str
    channel_id: str
    message_id: str
    success: bool
    thread_id: str
    error_message: str = ''


class ChatSidecarClient:
    """Thin HTTP wrapper around the local Node sidecar."""

    def __init__(self, host: str, port: int, timeout_sec: float = DEFAULT_TIMEOUT_SEC) -> None:
        self._base_url = f'http://{host}:{port}'
        self._timeout_sec = timeout_sec

    def health(self) -> SidecarHealth:
        """Return sidecar health state."""
        payload = self._request_json('GET', '/healthz')
        return SidecarHealth(
            active_adapters=tuple(payload.get('active_adapters', [])),
            gateway_connected=bool(payload.get('gateway_connected', False)),
            message=str(payload.get('message', '')),
            sidecar_reachable=bool(payload.get('sidecar_reachable', True)),
            state_backend=str(payload.get('state_backend', 'unknown')),
            status=str(payload.get('status', 'error')),
        )

    def send_message(
        self,
        *,
        target_type: int,
        adapter_name: str,
        target_id: str,
        text: str,
    ) -> SendMessageResult:
        """Send a message through the sidecar send API."""
        payload = self._request_json(
            'POST',
            '/api/v1/messages',
            {
                'target': {
                    'target_type': int(target_type),
                    'adapter_name': adapter_name,
                    'target_id': target_id,
                },
                'text': text,
            },
        )
        return SendMessageResult(
            adapter_name=str(payload.get('adapter_name', '')),
            channel_id=str(payload.get('channel_id', '')),
            message_id=str(payload.get('message_id', '')),
            success=bool(payload.get('success', False)),
            thread_id=str(payload.get('thread_id', '')),
            error_message=str(payload.get('error_message', '')),
        )

    def create_thread(
        self,
        *,
        parent_target_type: int,
        adapter_name: str,
        parent_target_id: str,
        thread_title: str,
        initial_text: str,
        subscribe: bool,
    ) -> CreateThreadResult:
        """Create a thread under a parent channel and optionally subscribe to it."""
        payload = self._request_json(
            'POST',
            '/api/v1/threads',
            {
                'parent_target': {
                    'target_type': int(parent_target_type),
                    'adapter_name': adapter_name,
                    'target_id': parent_target_id,
                },
                'thread_title': thread_title,
                'initial_text': initial_text,
                'subscribe': bool(subscribe),
            },
        )
        return CreateThreadResult(
            adapter_name=str(payload.get('adapter_name', '')),
            channel_id=str(payload.get('channel_id', '')),
            message_id=str(payload.get('message_id', '')),
            success=bool(payload.get('success', False)),
            thread_id=str(payload.get('thread_id', '')),
            error_message=str(payload.get('error_message', '')),
        )

    def iter_events(
        self,
        *,
        last_event_id: str | None = None,
        stop_checker: Optional[Callable[[], bool]] = None,
    ) -> Iterator[dict[str, Any]]:
        """Yield normalized sidecar SSE events until disconnected."""
        headers = {'Accept': 'text/event-stream'}
        if last_event_id:
            headers['Last-Event-ID'] = str(last_event_id)

        request = urllib_request.Request(
            self._base_url + '/api/v1/events',
            headers=headers,
            method='GET',
        )

        try:
            response = urllib_request.urlopen(request, timeout=self._timeout_sec)
        except urllib_error.HTTPError as exc:
            raise SidecarClientError(f'Sidecar event stream failed: HTTP {exc.code}') from exc
        except urllib_error.URLError as exc:
            raise SidecarClientError(f'Sidecar event stream failed: {exc.reason}') from exc

        event_id: str | None = None
        data_lines: list[str] = []
        try:
            while True:
                if stop_checker is not None and stop_checker():
                    return

                raw_line = response.readline()
                if not raw_line:
                    return

                line = raw_line.decode('utf-8').rstrip('\r\n')
                if not line:
                    if not data_lines:
                        event_id = None
                        continue
                    data = json.loads('\n'.join(data_lines))
                    if not isinstance(data, dict):
                        raise SidecarClientError('SSE event payload must be a JSON object')
                    if event_id is not None:
                        data['id'] = event_id
                    yield data
                    data_lines = []
                    event_id = None
                    continue

                if line.startswith(':'):
                    continue
                if line.startswith('id:'):
                    event_id = line[3:].strip()
                    continue
                if line.startswith('data:'):
                    data_lines.append(line[5:].lstrip())
        finally:
            response.close()

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        data = None
        headers = {'Accept': 'application/json'}
        if payload is not None:
            data = json.dumps(payload).encode('utf-8')
            headers['Content-Type'] = 'application/json'

        request = urllib_request.Request(
            self._base_url + path,
            data=data,
            headers=headers,
            method=method,
        )

        try:
            with urllib_request.urlopen(request, timeout=self._timeout_sec) as response:
                raw_body = response.read().decode('utf-8')
        except urllib_error.HTTPError as exc:
            body = exc.read().decode('utf-8', errors='replace')
            raise SidecarClientError(f'Sidecar API failed: HTTP {exc.code}: {body}') from exc
        except urllib_error.URLError as exc:
            raise SidecarClientError(f'Sidecar API failed: {exc.reason}') from exc

        try:
            parsed = json.loads(raw_body) if raw_body else {}
        except json.JSONDecodeError as exc:
            raise SidecarClientError(f'Sidecar API returned invalid JSON: {raw_body!r}') from exc
        if not isinstance(parsed, dict):
            raise SidecarClientError('Sidecar API payload must be a JSON object')
        return parsed
