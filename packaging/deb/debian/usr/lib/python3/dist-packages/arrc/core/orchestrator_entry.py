"""ARRC Core entry point.

Run with: python -m arrc.core.orchestrator
"""

from __future__ import annotations

import asyncio
import sys

from arrc.core.config import load_config
from arrc.core.logging import setup_logging, logger
from arrc.core.orchestrator import Orchestrator
from arrc.persistence.database import init_db


async def main() -> int:
    config = load_config()
    setup_logging(level=config.log_level, debug=config.debug)

    logger.info("ARRC Core starting", extra={"component": "core", "config": config_to_dict_safe(config)})

    db = init_db(config.sqlite_path)

    orch = Orchestrator(config=config, db=db)
    await orch.start()

    try:
        # Keep running until interrupted
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        logger.info("Shutdown requested", extra={"component": "core"})
    finally:
        await orch.stop()
        db.close()

    return 0


def config_to_dict_safe(config) -> dict:
    from arrc.core.config import config_to_dict
    return config_to_dict(config)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
