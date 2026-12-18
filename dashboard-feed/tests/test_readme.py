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


def mount_table() -> dict[str, str]:
    """The Install section's mount table: each row's source and its "Set by" cell."""
    rows = {}
    for line in install_section().splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.strip().startswith("| `") and len(cells) == 3:
            rows[cells[0].strip("`")] = cells[2]
    return rows


def test_the_install_section_names_every_folder_and_volume_the_stack_mounts() -> None:
    # Given the folders and named volumes docker-compose.yml mounts
    sources = mounted_sources()
    assert "$DASHBOARD_FEED_ROOT/config" in sources
    assert "web-fonts" in sources

    # When a reader looks them up in the Install section's mount table
    table = mount_table()
    assert table, "no mount table found in the Install section"

    # Then it lists exactly those, each with the .env value that sets it
    assert sorted(table) == sorted(sources)
    for source, set_by in table.items():
        variable = re.match(r"\$(\w+)/", source)
        expected = f"`{variable.group(1)}`" if variable else "none: Docker manages it"
        assert set_by == expected, source
