"""Entry point for ARRC Desktop Command Center.

Run with: python -m arrc.desktop.main
"""

from __future__ import annotations

import sys

from arrc.desktop.application import DesktopApplication


def main() -> int:
    app = DesktopApplication()
    if not app.initialize():
        return 1
    try:
        return app.run()
    finally:
        app.shutdown()


if __name__ == "__main__":
    sys.exit(main())
