"""Writing config.yml."""

import os
import shutil
import stat
from pathlib import Path
from typing import Any

import yaml

from dashboard_feed.config import Settings

_HEADER = "# Written by `dashboard-feed setup`.\n"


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


def write_config(config_file: Path, keys: dict[str, Any], postcode: str) -> None:
    """Validate and write a complete config from the keys and a postcode, keeping
    the previous file as config.yml.bak."""
    settings = {
        "tfl": {"app_key": keys["tfl"]["app_key"]},
        "rail": {"api_key": keys["rail"]["api_key"]},
        "schedule": {
            "sleep_start": _Clock("00:30"),
            "sleep_end": _Clock("06:30"),
            "refresh_seconds": 60,
        },
        "boards": [],
        "bus_stops": [],
        "weather": {"postcode": postcode, "days": 5},
        "timezone": "Europe/London",
    }
    Settings.model_validate(settings)
    shutil.copy(config_file, config_file.with_name(config_file.name + ".bak"))
    # Written beside config.yml and renamed over it, so a failed write never leaves
    # a half-written config.
    temporary = config_file.with_name(config_file.name + ".tmp")
    try:
        temporary.write_text(
            _HEADER + yaml.dump(settings, Dumper=_Dumper, sort_keys=False),
            encoding="utf-8",
        )
        os.chmod(temporary, stat.S_IMODE(config_file.stat().st_mode))
        os.replace(temporary, config_file)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
