"""Writing config.yml."""

import os
import stat
import tempfile
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from dashboard_feed.config import Bins, Rail, Settings, Terminus

_HEADER = "# Written by `dashboard-feed setup`.\n"

# The optional blocks setup never asks about: it checks each and writes it back.
KEPT_BLOCKS: dict[str, type[BaseModel]] = {"terminus": Terminus, "bins": Bins}


class _Clock(str):
    """A clock time, written quoted so config.yml reads it back as one."""


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(
    _Clock,
    lambda dumper, data: dumper.represent_scalar(
        "tag:yaml.org,2002:str", str(data), style='"'
    ),
)


def write_config(
    config_file: Path,
    keys: dict[str, Any],
    postcode: str,
    boards: list[dict[str, Any]],
    bus_stops: list[dict[str, str]],
) -> Path:
    """Validate and write a complete config from the keys and a postcode, keeping
    the previous file beside it with .bak appended; return the backup's path."""
    settings = {
        "tfl": {"app_key": keys["tfl"]["app_key"]},
        "rail": {
            name: keys["rail"][name]
            # pylint: disable-next=not-an-iterable  # pydantic's class property
            for name in Rail.model_fields
            if keys["rail"].get(name) is not None
        },
        "schedule": {
            "sleep_start": _Clock("00:30"),
            "sleep_end": _Clock("06:30"),
            "refresh_seconds": 60,
        },
        "boards": boards,
        "bus_stops": bus_stops,
        "weather": {"postcode": postcode, "days": 5},
        "timezone": "Europe/London",
    }
    for name in KEPT_BLOCKS:
        if keys.get(name) is not None:
            settings[name] = keys[name]
    Settings.model_validate(settings)
    # A symlinked config.yml keeps its link: write the file it points at.
    config_file = config_file.resolve()
    mode = stat.S_IMODE(config_file.stat().st_mode)
    backup = config_file.with_name(config_file.name + ".bak")
    _replace(backup, config_file.read_bytes(), mode)
    text = _HEADER + yaml.dump(settings, Dumper=_Dumper, sort_keys=False)
    _replace(config_file, text.encode("utf-8"), mode)
    return backup


def _replace(target: Path, content: bytes, mode: int) -> None:
    """Write content to target through a private temporary file beside it, synced
    to disk before it is renamed over target, so target is never half-written and
    the keys are never readable by others on the way."""
    # Named .config.yml.<random>, which git ignores, in case setup is killed first.
    descriptor, temporary = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.name}."
    )
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
