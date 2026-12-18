"""The Python that CI and development use is the one the image ships."""

import re
from pathlib import Path

PROJECT = Path(__file__).parents[1]


def _pinned() -> str:
    return (PROJECT / ".python-version").read_text(encoding="utf-8").strip()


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
