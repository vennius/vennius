#!/usr/bin/env python3
"""Update the WakaTime coding-activity section of README.md."""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
README_PATH = ROOT / "README.md"

START_MARKER = "<!-- WAKATIME:START -->"
END_MARKER = "<!-- WAKATIME:END -->"

INNER_WIDTH = 46
CONTENT_WIDTH = INNER_WIDTH - 2
NAME_WIDTH = 16
TIME_WIDTH = 10
BAR_WIDTH = 9

RANGE_LABELS = {
    "all_time": "all time",
    "last_7_days": "last 7 days",
    "last_30_days": "last 30 days",
    "last_6_months": "last 6 months",
    "last_year": "last year",
}


def fetch_stats(token: str, time_range: str) -> dict[str, Any]:
    url = f"https://wakatime.com/api/v1/users/current/stats/{time_range}"
    credentials = base64.b64encode(token.encode("utf-8")).decode("ascii")
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Authorization": f"Basic {credentials}",
            "User-Agent": "vennius-readme-wakatime-updater",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(
            f"WakaTime API request failed with HTTP {exc.code}: {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach the WakaTime API: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("WakaTime API returned invalid JSON") from exc

    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("WakaTime API response is missing the 'data' object")
    return data


def format_duration(total_seconds: float) -> str:
    total_minutes = int(round(total_seconds / 60))
    hours, minutes = divmod(total_minutes, 60)
    if hours == 0:
        return f"{minutes}m"
    return f"{hours}h {minutes:02d}m"


def truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    return text[: width - 1] + "…"


def center_text(text: str, width: int = CONTENT_WIDTH) -> str:
    text = text[:width]
    left_padding = (width - len(text)) // 2
    return " " * left_padding + text


def build_rows(data: dict[str, Any]) -> list[str]:
    languages = data.get("languages")
    if not isinstance(languages, list) or not languages:
        raise RuntimeError("WakaTime response contains no language stats")

    total_seconds = float(
        data.get("total_seconds_including_other_language")
        or data.get("total_seconds")
        or 0
    )

    def seconds_of(item: dict[str, Any]) -> float:
        try:
            return float(item.get("total_seconds") or 0)
        except (TypeError, ValueError):
            return 0.0

    valid = [item for item in languages if isinstance(item, dict)]
    top = sorted(valid, key=seconds_of, reverse=True)[:5]
    rows: list[str] = []

    for item in top:
        name = truncate(str(item.get("name", "Unknown")), NAME_WIDTH)
        seconds = seconds_of(item)

        raw_percent = item.get("percent")
        if isinstance(raw_percent, (int, float)) and not isinstance(raw_percent, bool):
            percent = float(raw_percent)
        elif total_seconds > 0:
            percent = seconds / total_seconds * 100
        else:
            percent = 0.0

        bar_percent = max(0.0, min(percent, 100.0))
        filled = max(0, min(BAR_WIDTH, round(bar_percent / 100 * BAR_WIDTH)))
        bar = "█" * filled + "░" * (BAR_WIDTH - filled)

        duration = format_duration(seconds)
        if len(duration) > TIME_WIDTH:
            duration = duration[:TIME_WIDTH]

        row = (
            f"{name:<{NAME_WIDTH}} "
            f"{duration:<{TIME_WIDTH}} "
            f"{bar} "
            f"{percent:>5.1f}%"
        )
        rows.append(row.ljust(CONTENT_WIDTH)[:CONTENT_WIDTH])

    return rows


def render_block(rows: list[str], time_range: str) -> str:
    range_label = RANGE_LABELS.get(time_range, time_range.replace("_", " "))
    subtitle = center_text(f"top programming languages · {range_label}")

    empty_line = "│" + " " * INNER_WIDTH + "│"

    def content_line(text: str) -> str:
        return "│ " + text[:CONTENT_WIDTH].ljust(CONTENT_WIDTH) + " │"

    title = "coding activity"
    top_line = "╭─ " + title + " " + "─" * (INNER_WIDTH - len(title) - 3) + "╮"
    bottom_line = "╰" + "─" * INNER_WIDTH + "╯"

    box_lines = [
        top_line,
        empty_line,
        content_line(subtitle),
        empty_line,
        *[content_line(row) for row in rows],
        empty_line,
        bottom_line,
    ]

    lines = [
        '<div align="center">',
        "",
        "<pre>",
        *box_lines,
        "</pre>",
        "",
        "</div>",
    ]
    return "\n".join(lines)


def update_readme(original: str, block: str) -> str:
    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        re.DOTALL,
    )
    matches = pattern.findall(original)
    if len(matches) != 1:
        raise RuntimeError(
            "README.md must contain exactly one "
            f"{START_MARKER} ... {END_MARKER} block (found {len(matches)})"
        )

    replacement = f"{START_MARKER}\n{block}\n{END_MARKER}"
    return pattern.sub(lambda _: replacement, original, count=1)


def main() -> int:
    token = os.environ.get("WAKATIME_TOKEN", "").strip()
    if not token:
        print(
            "error: WAKATIME_TOKEN is not set. "
            "Add it as a repository Actions secret.",
            file=sys.stderr,
        )
        return 1

    time_range = (
        os.environ.get("WAKATIME_RANGE", "last_6_months").strip() or "last_6_months"
    )
    data = fetch_stats(token, time_range)
    if data.get("is_up_to_date") is False:
        print(
            "warning: WakaTime stats may still be refreshing; using cached data.",
            file=sys.stderr,
        )

    rows = build_rows(data)
    block = render_block(rows, time_range)

    original = README_PATH.read_text(encoding="utf-8")
    updated = update_readme(original, block)
    if updated == original:
        print("README.md is already up to date.")
        return 0

    README_PATH.write_text(updated, encoding="utf-8")
    print("Updated README.md with the latest WakaTime stats.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
