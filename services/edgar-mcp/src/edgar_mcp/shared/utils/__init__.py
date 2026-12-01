# mcp-scaffold-commit: 4133954aa0a2, timestamp: 2026-11-30T10:39:20+00:00

"""Helpers more than one layer uses, such as a formatter or a date rule.

See `shared/__init__.py`.
"""

from edgar_mcp.shared.utils.deadline import call_deadline
from edgar_mcp.shared.utils.deadline import seconds_left

__all__ = ["call_deadline", "seconds_left"]
