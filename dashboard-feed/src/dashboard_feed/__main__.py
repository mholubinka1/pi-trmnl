"""Console entry point for dashboard-feed."""

import logging

from dashboard_feed import __version__

logger = logging.getLogger(__name__)


def main() -> None:
    """Log the installed version at INFO on start."""
    logging.basicConfig(level=logging.INFO)
    logger.info("dashboard-feed %s", __version__)


if __name__ == "__main__":
    main()
