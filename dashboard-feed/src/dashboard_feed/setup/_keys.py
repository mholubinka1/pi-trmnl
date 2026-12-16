"""Reading the keys setup keeps."""

from pathlib import Path
from typing import Any

from dashboard_feed.config import load_config_yaml

_KEYS = (("tfl", "app_key"), ("rail", "api_key"))


def missing_key(config_file: Path) -> tuple[str | None, dict[str, Any]]:
    """The config's mapping and the first key (as section.name) that is absent or
    still a template placeholder, or None when both are filled in."""
    raw = load_config_yaml(config_file)
    config: dict[str, Any] = raw if isinstance(raw, dict) else {}
    for section, name in _KEYS:
        block = config.get(section)
        value = block.get(name) if isinstance(block, dict) else None
        if not isinstance(value, str) or not value.strip() or value.startswith("<"):
            return f"{section}.{name}", config
    return None, config
