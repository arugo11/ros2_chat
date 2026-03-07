"""Utility helpers for ros2_chat."""

from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
from typing import Iterable

try:
    from ament_index_python.packages import get_package_share_directory
except Exception:  # pragma: no cover - ROS runtime dependent import
    get_package_share_directory = None  # type: ignore[assignment]


DEFAULT_ENV_FILE_NAME = '.env'


@lru_cache(maxsize=1)
def resolve_package_share() -> Path | None:
    """Return installed package share directory when available."""
    if get_package_share_directory is None:
        return None
    try:
        return Path(get_package_share_directory('ros2_chat'))
    except Exception:
        return None


def resolve_source_root() -> Path:
    """Return the source root for this package."""
    return Path(__file__).resolve().parents[1]


def resolve_sidecar_root() -> Path:
    """Return the sidecar directory in source or installed layout."""
    source_sidecar = resolve_source_root() / 'sidecar'
    if source_sidecar.is_dir() and (
        (source_sidecar / 'dist').is_dir() or (source_sidecar / 'node_modules').is_dir()
    ):
        return source_sidecar

    share = resolve_package_share()
    if share is not None:
        installed = share / 'sidecar'
        if installed.is_dir():
            return installed

    if source_sidecar.is_dir():
        return source_sidecar
    raise FileNotFoundError('Unable to locate sidecar directory')


def resolve_env_file() -> Path | None:
    """Locate a .env file for sidecar secrets if one exists."""
    env_file_override = os.environ.get('ROS2_CHAT_ENV_FILE')
    if env_file_override:
        candidate = Path(env_file_override).expanduser().resolve()
        if candidate.is_file():
            return candidate

    for base in (resolve_source_root(), Path.cwd()):
        candidate = base / DEFAULT_ENV_FILE_NAME
        if candidate.is_file():
            return candidate
    return None


def load_env_file(path: Path | None = None) -> dict[str, str]:
    """Parse a dotenv-like file without shell expansion."""
    candidate = path or resolve_env_file()
    if candidate is None or not candidate.is_file():
        return {}

    parsed: dict[str, str] = {}
    for raw_line in candidate.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            parsed[key] = value
    return parsed


def merge_environment(extra_mappings: Iterable[dict[str, str]]) -> dict[str, str]:
    """Merge environment mappings over a copy of the current environment."""
    merged = dict(os.environ)
    for mapping in extra_mappings:
        merged.update({key: value for key, value in mapping.items() if value})
    return merged
