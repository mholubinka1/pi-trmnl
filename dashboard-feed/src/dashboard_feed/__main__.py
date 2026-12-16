"""Console entry point for dashboard-feed."""

import argparse
import logging
import sys
from collections.abc import Callable
from pathlib import Path

import httpx

from dashboard_feed import __version__
from dashboard_feed.clock import SystemClock
from dashboard_feed.config import get_settings
from dashboard_feed.feed import Feed
from dashboard_feed.feed import serve as serve_feed
from dashboard_feed.lookup import find_station, find_stop
from dashboard_feed.setup import Console, StdioConsole, run_setup

logger = logging.getLogger(__name__)

_REPO_CONFIG = Path(__file__).resolve().parents[3] / "config.yml"
_LOOKUPS = {"find-stop": ("TfL", find_stop), "find-station": ("NaPTAN", find_station)}


def main(
    argv: list[str] | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
    serve: Callable[[Feed, int], None] = serve_feed,
    console: Console = StdioConsole(),  # noqa: B008  # stateless
) -> int:
    """Run the chosen command and return its exit code. A config that cannot be
    loaded exits through SystemExit(1) from get_settings instead."""
    parser = argparse.ArgumentParser(prog="dashboard-feed")
    parser.add_argument("--config-file", default="/config/config.yml")
    commands = parser.add_subparsers(dest="command")
    parser.add_argument("--port", type=int, default=8080)
    serve_parser = commands.add_parser("serve")
    # SUPPRESS keeps the top-level values when the options are not repeated after serve.
    serve_parser.add_argument("--config-file", default=argparse.SUPPRESS)
    serve_parser.add_argument("--port", type=int, default=argparse.SUPPRESS)
    setup_parser = commands.add_parser("setup")
    setup_parser.add_argument("--config-file", type=Path, default=_REPO_CONFIG)
    commands.add_parser("find-stop").add_argument("name")
    commands.add_parser("find-station").add_argument("name")
    args = parser.parse_args(argv)
    if args.command == "setup":
        return run_setup(args.config_file, transport, console)
    if args.command in _LOOKUPS:
        service, lookup = _LOOKUPS[args.command]
        try:
            return lookup(args.name, transport)
        except httpx.HTTPError as error:
            # str(error) of a status error spans two lines and a timeout's is empty.
            reason = next(iter(str(error).splitlines()), "") or type(error).__name__
            print(f"{service} request failed: {reason}", file=sys.stderr)
            return 1
    logging.basicConfig(level=logging.INFO)
    logger.info("dashboard-feed %s", __version__)
    settings = get_settings(args.config_file)
    logger.info("Loaded settings for %d boards", len(settings.boards))
    with Feed(settings, SystemClock()) as feed:
        try:
            serve(feed, args.port)
        except KeyboardInterrupt:
            logger.info("Stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
