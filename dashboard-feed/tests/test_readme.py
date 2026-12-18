import re
from pathlib import Path

import yaml

CHECKOUT = Path(__file__).resolve().parents[2]


def install_section() -> str:
    """The README's Install section: from its heading to the next top-level one."""
    readme = (CHECKOUT / "README.md").read_text(encoding="utf-8")
    start = readme.index("\n## Install\n")
    end = readme.find("\n## ", start + 1)
    return readme[start : end if end != -1 else None]


def mounted_sources() -> set[str]:
    """Every host folder and named volume the stack mounts, written as the README
    writes them: $VAR/path for a folder, the bare name for a volume."""
    compose = yaml.safe_load((CHECKOUT / "docker-compose.yml").read_text("utf-8"))
    sources = set()
    for service in compose["services"].values():
        for volume in service.get("volumes", []):
            source = volume.split(":/", 1)[0]
            # ${VAR:?message} and ${VAR} are both $VAR to the reader.
            sources.add(re.sub(r"\$\{(\w+)(:\?[^}]*)?\}", r"$\1", source))
    return sources


def test_the_install_section_names_every_folder_and_volume_the_stack_mounts() -> None:
    # Given the folders and named volumes docker-compose.yml mounts
    sources = mounted_sources()
    assert "$DASHBOARD_FEED_ROOT/config" in sources
    assert "web-fonts" in sources

    # When a reader follows the README's Install section
    section = install_section()

    # Then it names every one of them
    missing = sorted(source for source in sources if f"`{source}" not in section)
    assert missing == []
