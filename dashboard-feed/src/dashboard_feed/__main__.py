"""Console entry point for dashboard-feed."""

import argparse
import logging

import httpx

from dashboard_feed import __version__
from dashboard_feed.config import get_settings
from dashboard_feed.lookup import find_station, find_stop

logger = logging.getLogger(__name__)


def main(
    argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None
) -> int:
    """Log the version, then run the chosen command and return the exit code."""
    parser = argparse.ArgumentParser(prog="dashboard-feed")
    parser.add_argument("--config-file", default="/config/config.yml")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("serve")
    commands.add_parser("find-stop").add_argument("name")
    commands.add_parser("find-station").add_argument("name")
    args = parser.parse_args(argv)
    if args.command == "find-station":
        return find_station(args.name, transport)
    if args.command == "find-stop":
        return find_stop(args.name, transport)
    logging.basicConfig(level=logging.INFO)
    logger.info("dashboard-feed %s", __version__)
    settings = get_settings(args.config_file)
    logger.info("Loaded settings for %d boards", len(settings.boards))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
