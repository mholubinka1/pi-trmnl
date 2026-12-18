"""The Python that CI and development use is the one the image ships."""

import re
import sys
from pathlib import Path

PROJECT = Path(__file__).parents[1]


def _pinned() -> str:
    pin = PROJECT / ".python-version"
    assert pin.is_file(), f"{pin.name} is missing: it pins the Python CI and uv use"
    return pin.read_text(encoding="utf-8").strip()


def _shipped() -> set[str]:
    dockerfile = (PROJECT / "Dockerfile").read_text(encoding="utf-8")
    return set(re.findall(r"^FROM python:(\d+\.\d+)-", dockerfile, re.MULTILINE))


def test_the_pinned_python_is_the_one_the_image_ships() -> None:
    pinned, shipped = _pinned(), _shipped()
    assert shipped, "no FROM python:<major>.<minor>-… line in the Dockerfile to compare"
    assert shipped == {pinned}, (
        f".python-version pins {pinned}, but the Dockerfile's python FROM lines say "
        f"{', '.join(sorted(shipped))}: move the pin with the image"
    )


def test_the_suite_runs_on_the_pinned_python() -> None:
    running, pinned = f"{sys.version_info.major}.{sys.version_info.minor}", _pinned()
    assert (
        running == pinned
    ), f"the suite runs on Python {running}, but .python-version pins {pinned}"
