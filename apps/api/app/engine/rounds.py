"""Shared, deterministic ordering for counselling round codes.

Round codes are text because every admission system labels its rounds
differently (``"1"``, ``"ROUND_3"``, ``"Round 2 (General)"``). The one rule the
engine and the backend service need to agree on is that a trailing number is
compared numerically - round 10 comes after round 2 - so the final round of a
year is the highest key. Keeping the rule in one place stops the engine and the
service from silently disagreeing.
"""

from __future__ import annotations

import re

_TRAILING_NUMBER = re.compile(r"(\d+)$")


def round_sort_key(round_code: str) -> tuple[int, int, str]:
    """Order round codes deterministically, highest last.

    A trailing number is compared numerically (``"ROUND_10"`` is later than
    ``"ROUND_2"``). A code without one sorts after every numbered code,
    lexicographically, so unnumbered labels never displace a numbered round.
    The original text is the final tie-breaker, which makes the ordering total
    and stable regardless of input order.
    """
    text = round_code.strip()
    match = _TRAILING_NUMBER.search(text)
    if match:
        return (0, int(match.group(1)), text)
    return (1, 0, text)
