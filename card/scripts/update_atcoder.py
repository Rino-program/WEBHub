#!/usr/bin/env python3
"""Fetch AtCoder history ahead of time and rebuild the static card.

The browser never calls AtCoder: this script (run locally or by GitHub
Actions) fetches the public history JSON, validates it, writes a compact
snapshot to data/atcoder.json, and asks build.py to regenerate the site.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from card_common import (  # noqa: E402
    ATCODER_JSON_PATH,
    CARD_JSON_PATH,
    CardError,
    is_int,
    load_json,
    tier_for_rating,
    validate_https_url,
    write_atomic,
)

JST = timezone(timedelta(hours=9))
USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")
CONTEST_KEY_PATTERN = re.compile(r"^([A-Za-z0-9_]+)\.")
FETCH_ATTEMPTS = 3
FETCH_TIMEOUT_SECONDS = 30
USER_AGENT = (
    "Mozilla/5.0 (compatible; RinoCardUpdater/1.0; "
    "+https://rino-program.github.io/WEBHub/card/)"
)


class UpdateError(RuntimeError):
    """Raised when AtCoder data cannot be fetched or validated."""


def parse_start_time(value: Any, index: int) -> datetime:
    if not isinstance(value, str):
        raise UpdateError(f"Invalid StartTime in entry {index}: {value!r}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise UpdateError(f"Invalid StartTime in entry {index}: {value!r}") from exc
    if parsed.tzinfo is None:
        raise UpdateError(f"StartTime has no timezone in entry {index}: {value!r}")
    return parsed.astimezone(JST)


def extract_short_contest(value: Any, index: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise UpdateError(f"Invalid ContestScreenName in entry {index}: {value!r}")
    match = CONTEST_KEY_PATTERN.match(value.strip())
    if not match:
        raise UpdateError(
            f"Unexpected ContestScreenName in entry {index}: {value!r}"
        )
    return match.group(1).upper()


def require_int(
    entry: dict[str, Any],
    field: str,
    index: int,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    value = entry.get(field)
    if not is_int(value):
        raise UpdateError(f"Invalid {field} in entry {index}: {value!r}")
    if minimum is not None and value < minimum:
        raise UpdateError(f"{field} in entry {index} is out of range: {value!r}")
    if maximum is not None and value > maximum:
        raise UpdateError(f"{field} in entry {index} is out of range: {value!r}")
    return value


def rating_summary(history: list[dict[str, Any]]) -> dict[str, Any]:
    current = history[-1]
    highest_rating = max(item["rating"] for item in history)
    highest = next(item for item in history if item["rating"] == highest_rating)
    current_tier, current_label = tier_for_rating(current["rating"])
    highest_tier, highest_label = tier_for_rating(highest["rating"])
    return {
        "current": {
            "rating": current["rating"],
            "tier": current_tier,
            "tierLabel": current_label,
            "date": current["date"],
            "contest": current["contest"],
        },
        "highest": {
            "rating": highest["rating"],
            "tier": highest_tier,
            "tierLabel": highest_label,
            "date": highest["date"],
            "contest": highest["contest"],
        },
    }


def build_snapshot(
    payload: Any,
    *,
    user_id: str,
    profile_url: str,
    source_url: str,
    fetched_at: str,
) -> dict[str, Any]:
    """Validate raw AtCoder history JSON and return the compact snapshot."""
    if not isinstance(payload, list):
        raise UpdateError("AtCoder history JSON is not a list")

    rated: list[tuple[datetime, int, dict[str, Any]]] = []
    for index, entry in enumerate(payload):
        if not isinstance(entry, dict):
            raise UpdateError(f"Entry {index} is not an object")
        is_rated = entry.get("IsRated")
        if not isinstance(is_rated, bool):
            raise UpdateError(f"Invalid IsRated in entry {index}: {is_rated!r}")
        if not is_rated:
            continue

        old_rating = require_int(entry, "OldRating", index, minimum=0, maximum=10000)
        new_rating = require_int(entry, "NewRating", index, minimum=1, maximum=10000)
        performance = require_int(
            entry, "Performance", index, minimum=-10000, maximum=10000
        )
        place = require_int(entry, "Place", index, minimum=1, maximum=10_000_000)
        start_time = parse_start_time(entry.get("StartTime"), index)
        contest = extract_short_contest(entry.get("ContestScreenName"), index)

        record = {
            "contest": contest,
            "date": start_time.strftime("%Y-%m-%d"),
            "startTime": start_time.isoformat(),
            "oldRating": old_rating,
            "rating": new_rating,
            "diff": new_rating - old_rating,
            "performance": performance,
            "place": place,
        }
        rated.append((start_time, index, record))

    if not rated:
        raise UpdateError("No rated contests found in AtCoder history")

    rated.sort(key=lambda item: (item[0], item[1]))
    history = [record for _start, _index, record in rated]
    summary = rating_summary(history)

    # Validate that every historical rating maps to a known tier.
    for record in history:
        tier_for_rating(record["rating"])

    return {
        "userId": user_id,
        "profileUrl": profile_url,
        "source": source_url,
        "fetchedAt": fetched_at,
        "current": summary["current"],
        "highest": summary["highest"],
        "ratedMatches": len(history),
        "latest": dict(history[-1]),
        "history": history,
    }


def core_fingerprint(snapshot: dict[str, Any]) -> str:
    """Stable representation of the snapshot, ignoring the fetch timestamp."""
    return json.dumps(
        {key: value for key, value in snapshot.items() if key != "fetchedAt"},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def fetch_history(
    url: str,
    *,
    attempts: int = FETCH_ATTEMPTS,
    timeout: int = FETCH_TIMEOUT_SECONDS,
    opener: Callable[..., Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Any:
    """Fetch and parse the AtCoder history JSON with retries."""
    open_url = opener or urllib.request.urlopen
    last_error: Exception | None = None
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    for attempt in range(1, attempts + 1):
        try:
            with open_url(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                if status != 200:
                    raise UpdateError(f"Unexpected HTTP status: {status}")
                raw = response.read()
            return json.loads(raw.decode("utf-8"))
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            UpdateError,
        ) as exc:
            last_error = exc
            if attempt < attempts:
                print(
                    f"Fetch attempt {attempt}/{attempts} failed: {exc}. Retrying...",
                    file=sys.stderr,
                )
                sleep_fn(2 ** (attempt - 1))
    raise UpdateError(f"Failed to fetch AtCoder history JSON: {last_error}")


def load_atcoder_config(card: dict[str, Any]) -> tuple[str, str, str]:
    atcoder = card.get("atcoder")
    if not isinstance(atcoder, dict):
        raise UpdateError("content/card.json is missing the 'atcoder' object")
    user_id = atcoder.get("userId")
    if not isinstance(user_id, str) or not USER_ID_PATTERN.match(user_id):
        raise UpdateError(f"Invalid AtCoder userId: {user_id!r}")
    try:
        profile_url = validate_https_url(atcoder.get("profileUrl"), "atcoder.profileUrl")
        source_url = validate_https_url(atcoder.get("historyUrl"), "atcoder.historyUrl")
    except CardError as exc:
        raise UpdateError(str(exc)) from exc
    expected_profile = f"https://atcoder.jp/users/{user_id}"
    if profile_url.rstrip("/") != expected_profile:
        raise UpdateError(
            f"atcoder.profileUrl should be {expected_profile!r}, got {profile_url!r}"
        )
    if source_url != f"{expected_profile}/history/json":
        raise UpdateError(
            f"atcoder.historyUrl should be {expected_profile}/history/json, got {source_url!r}"
        )
    return user_id, profile_url, source_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Update prefetched AtCoder data and rebuild the digital card."
    )
    parser.add_argument(
        "--input",
        type=Path,
        metavar="PATH",
        help="Use a previously downloaded AtCoder history JSON instead of fetching.",
    )
    args = parser.parse_args(argv)

    try:
        card = load_json(CARD_JSON_PATH)
        if not isinstance(card, dict):
            raise UpdateError("content/card.json is not an object")
        user_id, profile_url, source_url = load_atcoder_config(card)

        if args.input:
            print(f"Reading AtCoder history from {args.input}")
            payload = load_json(args.input)
        else:
            print(f"Fetching AtCoder history: {source_url}")
            payload = fetch_history(source_url)

        fetched_at = datetime.now(JST).replace(microsecond=0).isoformat()
        snapshot = build_snapshot(
            payload,
            user_id=user_id,
            profile_url=profile_url,
            source_url=source_url,
            fetched_at=fetched_at,
        )

        changed = True
        if ATCODER_JSON_PATH.exists():
            try:
                existing = load_json(ATCODER_JSON_PATH)
                if (
                    isinstance(existing, dict)
                    and core_fingerprint(existing) == core_fingerprint(snapshot)
                ):
                    snapshot = existing
                    changed = False
            except CardError:
                changed = True

        if changed:
            write_atomic(
                ATCODER_JSON_PATH,
                json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
            )

        current = snapshot["current"]
        highest = snapshot["highest"]
        latest = snapshot["latest"]
        print(
            "AtCoder snapshot "
            + ("updated" if changed else "unchanged")
            + f": rated={snapshot['ratedMatches']}, "
            f"current={current['rating']} ({current['tier']}), "
            f"highest={highest['rating']} ({highest['tier']}), "
            f"latest={latest['contest']} perf={latest['performance']} ({latest['diff']:+d})"
        )

        import build  # Imported lazily so data helpers stay usable on their own.

        build_result = build.build_all()
        for path, did_change in build_result.items():
            print(f"{path}: {'updated' if did_change else 'unchanged'}")
        return 0
    except (UpdateError, CardError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
