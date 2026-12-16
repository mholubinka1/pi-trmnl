"""The setup command: writes config.yml from the keys and a home postcode."""

from dashboard_feed.setup._console import Console, SetupCancelled, StdioConsole
from dashboard_feed.setup._run import run_setup

__all__ = ["Console", "SetupCancelled", "StdioConsole", "run_setup"]
