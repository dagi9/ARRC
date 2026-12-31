"""ARRC — Autonomous Resource & Reasoning Coordinator.

Entry point for the ``arrc`` command. Prints usage information and
available subcommands.
"""

from __future__ import annotations

import sys


def main() -> int:
    """Print ARRC usage information."""
    print("ARRC — Autonomous Resource & Reasoning Coordinator v2.3.0")
    print()
    print("Available commands:")
    print("  arrc-desktop   Launch the Engineering Command Center (Desktop GUI)")
    print("  arrc-mcp       Start the ARRC stdio MCP server for Kilo integration")
    print()
    print("Examples:")
    print("  arrc-desktop   # Start the Desktop application")
    print("  arrc-mcp       # Start the MCP server for Kilo")
    print()
    print("For more information, see https://github.com/dagi9/ARRC")
    return 0


if __name__ == "__main__":
    sys.exit(main())
