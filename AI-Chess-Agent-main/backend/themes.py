"""
Reads training_log.txt back so earlier games influence the next analysis.

log_training_theme_tool appends lines like:
    [2026-12-01 14:03] White (Move 12): Hanging Piece
This module counts how often each theme appears, so the Head Coach can call
out a recurring weakness instead of treating every game as a blank slate.
"""
import os
import re
from collections import Counter
from typing import List, Tuple

LOG_PATH = "training_log.txt"
_LINE = re.compile(r"^\[[^\]]+\]\s+\w+\s+\(Move\s+\d+\):\s*(?P<theme>.+?)\s*$")


def recurring_themes(path: str = LOG_PATH, min_count: int = 2, limit: int = 5) -> List[Tuple[str, int]]:
    """Return [(theme, count)] for themes logged at least `min_count` times, most common first."""
    if not os.path.isfile(path):
        return []
    counts: Counter = Counter()
    display: dict = {}
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = _LINE.match(line.strip())
            if not m:
                continue
            theme = m.group("theme")
            key = theme.lower()
            counts[key] += 1
            display.setdefault(key, theme)
    return [(display[k], c) for k, c in counts.most_common() if c >= min_count][:limit]


def themes_prompt_block(path: str = LOG_PATH) -> str:
    """A prompt fragment describing recurring themes, or '' if there are none."""
    themes = recurring_themes(path)
    if not themes:
        return ""
    listed = ", ".join(f"{t} (x{c})" for t, c in themes)
    return (
        f"Recurring weaknesses logged in this player's earlier games: {listed}.\n"
        f"If any mistake in this game repeats one of these themes, say so in `overview_markdown` "
        f"as a recurring pattern.\n\n"
    )
