#!/usr/bin/env python3
"""Update the AtCoder rating display in index.html from AtCoder's history JSON."""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ATCODER_USER = "yakiringo"
HISTORY_URL = f"https://atcoder.jp/users/{ATCODER_USER}/history/json"
INDEX_PATH = Path(__file__).resolve().parents[2] / "index.html"

START_MARKER = "<!-- atcoder-rating:start -->"
END_MARKER = "<!-- atcoder-rating:end -->"

JST = timezone(timedelta(hours=9))

# AtCoder official rating colors (rating >= threshold).
COLOR_THRESHOLDS: tuple[tuple[int, str], ...] = (
    (2800, "red"),
    (2400, "orange"),
    (2000, "yellow"),
    (1600, "blue"),
    (1200, "cyan"),
    (800, "green"),
    (400, "brown"),
    (0, "gray"),
)

FETCH_ATTEMPTS = 3
FETCH_TIMEOUT_SECONDS = 30


class UpdateError(Exception):
    """Raised when data or template validation fails."""


def rating_color(rating: int) -> str:
    if not isinstance(rating, int) or isinstance(rating, bool) or rating < 0:
        raise UpdateError(f"Invalid rating value: {rating!r}")
    for threshold, name in COLOR_THRESHOLDS:
        if rating >= threshold:
            return name
    raise UpdateError(f"Unknown rating color for rating: {rating!r}")


def fetch_history() -> Any:
    last_error: Exception | None = None
    for attempt in range(1, FETCH_ATTEMPTS + 1):
        try:
            request = urllib.request.Request(
                HISTORY_URL,
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; WEBHubRatingUpdater/1.0)"
                },
            )
            with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
                if response.status != 200:
                    raise UpdateError(f"Unexpected HTTP status: {response.status}")
                raw = response.read()
            return json.loads(raw.decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < FETCH_ATTEMPTS:
                print(
                    f"Fetch attempt {attempt}/{FETCH_ATTEMPTS} failed: {exc}. Retrying...",
                    file=sys.stderr,
                )
                time.sleep(2 ** (attempt - 1))
    raise UpdateError(f"Failed to fetch AtCoder history JSON: {last_error}")


def parse_start_time(value: Any, entry_index: int) -> datetime:
    if not isinstance(value, str):
        raise UpdateError(f"Invalid StartTime in entry {entry_index}: {value!r}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise UpdateError(f"Invalid StartTime in entry {entry_index}: {value!r}") from exc
    if parsed.tzinfo is None:
        raise UpdateError(f"StartTime has no timezone in entry {entry_index}: {value!r}")
    return parsed.astimezone(JST)


def extract_ratings(payload: Any) -> tuple[int, datetime, int, datetime]:
    """Return (current_rating, current_date, highest_rating, highest_first_date)."""
    if not isinstance(payload, list):
        raise UpdateError("AtCoder history JSON is not a list")

    rated: list[tuple[datetime, int]] = []
    for index, entry in enumerate(payload):
        if not isinstance(entry, dict):
            raise UpdateError(f"Entry {index} is not an object")
        if entry.get("IsRated") is not True:
            continue

        new_rating = entry.get("NewRating")
        if (
            not isinstance(new_rating, int)
            or isinstance(new_rating, bool)
            or new_rating <= 0
        ):
            raise UpdateError(f"Invalid NewRating in entry {index}: {new_rating!r}")

        start_time = parse_start_time(entry.get("StartTime"), index)
        rated.append((start_time, new_rating))

    if not rated:
        raise UpdateError("No rated contests found in AtCoder history")

    ordered = sorted(rated, key=lambda item: item[0])
    current_date, current_rating = ordered[-1]
    highest_rating = max(rating for _, rating in ordered)
    highest_first_date = min(
        start_time for start_time, rating in ordered if rating == highest_rating
    )

    # Validate that every rating maps to a known color.
    rating_color(current_rating)
    rating_color(highest_rating)

    return current_rating, current_date, highest_rating, highest_first_date


def format_date(value: datetime) -> str:
    return f"{value.year}年{value.month}月{value.day}日"


def render_display(
    current_rating: int,
    current_date: datetime,
    highest_rating: int,
    highest_first_date: datetime,
) -> str:
    current_color = rating_color(current_rating)
    highest_color = rating_color(highest_rating)

    if current_color == highest_color:
        label = "最高レート"
        value = highest_rating
        value_date = highest_first_date
    else:
        label = "現在レート"
        value = current_rating
        value_date = current_date

    value_color = rating_color(value)
    # By the display rule, the displayed rating's color is always the current rating's color.
    if value_color != current_color:
        raise UpdateError(
            f"Internal color mismatch: displayed={value_color}, current={current_color}"
        )

    return (
        f"{label} "
        f'<span class="atcoder-rating-value atcoder-rating--{value_color}">{value}</span> '
        f"({format_date(value_date)})"
    )


def update_html(html: str, fragment: str) -> str:
    if html.count(START_MARKER) != 1 or html.count(END_MARKER) != 1:
        raise UpdateError(
            "Expected exactly one atcoder-rating marker pair in index.html"
        )

    pattern = re.compile(
        re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER),
        re.DOTALL,
    )
    if len(pattern.findall(html)) != 1:
        raise UpdateError("atcoder-rating markers are out of order in index.html")

    return pattern.sub(
        lambda _match: f"{START_MARKER}{fragment}{END_MARKER}",
        html,
        count=1,
    )


def write_atomic(path: Path, content: str) -> None:
    temporary = path.with_name(f"{path.name}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as file:
            file.write(content)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main() -> int:
    try:
        payload = fetch_history()
        current_rating, current_date, highest_rating, highest_first_date = extract_ratings(payload)
        fragment = render_display(
            current_rating,
            current_date,
            highest_rating,
            highest_first_date,
        )

        with INDEX_PATH.open("r", encoding="utf-8", newline="") as file:
            html = file.read()

        new_html = update_html(html, fragment)
        if new_html == html:
            print(
                f"AtCoder rating display is already up to date: "
                f"A={current_rating}, B={highest_rating}"
            )
            return 0

        write_atomic(INDEX_PATH, new_html)
        print(
            f"Updated {INDEX_PATH.name}: "
            f"A={current_rating} ({format_date(current_date)}), "
            f"B={highest_rating} ({format_date(highest_first_date)})"
        )
        return 0
    except UpdateError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
