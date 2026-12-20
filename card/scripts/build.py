#!/usr/bin/env python3
"""Render the static digital name card from content + prefetched AtCoder data.

Outputs (committed so GitHub Pages can serve them directly):
  * index.html     - fully pre-rendered page with inline QR SVG
  * data/atcoder.js - chart data exposed as a local script (no fetch/XHR)
  * sw.js          - service worker with a content-hash cache version

Only the Python standard library is required.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from card_common import (  # noqa: E402
    ALLOWED_LINK_ICONS,
    ATCODER_JS_PATH,
    ATCODER_JSON_PATH,
    CARD_JSON_PATH,
    CARD_ROOT,
    INDEX_PATH,
    QR_SVG_PATH,
    SW_PATH,
    SW_TEMPLATE_PATH,
    TEMPLATE_PATH,
    CardError,
    is_int,
    load_json,
    normalize_newlines,
    tier_for_rating,
    validate_https_url,
    write_if_changed,
)

JST = timezone(timedelta(hours=9))
USER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")
LINK_ID_PATTERN = re.compile(r"^[a-z0-9-]+$")
CONTEST_PATTERN = re.compile(r"^[A-Z0-9_]+$")
PLACEHOLDER_PATTERN = re.compile(r"\{\{([a-z0-9_]+)\}\}")

# Files cached by the service worker, relative to card/.
PRECACHE_FILES: tuple[str, ...] = (
    "index.html",
    "manifest.webmanifest",
    "data/atcoder.js",
    "assets/css/style.css",
    "assets/js/app.js",
    "assets/fonts/space-grotesk-latin.woff2",
    "assets/fonts/jetbrains-mono-latin.woff2",
    "assets/img/avatar.webp",
    "assets/icons/favicon.svg",
    "assets/icons/icon-192.png",
    "assets/icons/icon-512.png",
    "assets/icons/icon-maskable-512.png",
    "assets/icons/apple-touch-icon.png",
)

def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _require_str(container: dict[str, Any], key: str, where: str) -> str:
    value = container.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CardError(f"{where}.{key} must be a non-empty string")
    return value


def validate_avatar_path(avatar: Any) -> str:
    if not isinstance(avatar, str) or not avatar:
        raise CardError("person.avatar must be a non-empty relative path")
    path = PurePosixPath(avatar)
    if path.is_absolute() or ".." in path.parts or "\\" in avatar:
        raise CardError(f"person.avatar must be a safe relative path: {avatar!r}")
    if not (CARD_ROOT / avatar).is_file():
        raise CardError(f"person.avatar file not found: {avatar}")
    return avatar


def validate_card(card: Any) -> dict[str, Any]:
    if not isinstance(card, dict):
        raise CardError("content/card.json must contain a JSON object")

    canonical = validate_https_url(card.get("canonicalUrl"), "canonicalUrl")
    if not canonical.endswith("/") or any(ch in canonical for ch in "?#"):
        raise CardError("canonicalUrl must be a directory URL ending with '/'")
    _require_str(card, "title", "card")
    _require_str(card, "description", "card")

    person = card.get("person")
    if not isinstance(person, dict):
        raise CardError("card.person must be an object")
    for key in ("name", "kana", "tagline", "avatarAlt"):
        _require_str(person, key, "person")
    validate_avatar_path(person.get("avatar"))

    atcoder = card.get("atcoder")
    if not isinstance(atcoder, dict):
        raise CardError("card.atcoder must be an object")
    user_id = _require_str(atcoder, "userId", "atcoder")
    if not USER_ID_PATTERN.match(user_id):
        raise CardError(f"atcoder.userId is invalid: {user_id!r}")
    profile_url = validate_https_url(atcoder.get("profileUrl"), "atcoder.profileUrl")
    history_url = validate_https_url(atcoder.get("historyUrl"), "atcoder.historyUrl")
    if profile_url.rstrip("/") != f"https://atcoder.jp/users/{user_id}":
        raise CardError("atcoder.profileUrl does not match atcoder.userId")
    if history_url != f"https://atcoder.jp/users/{user_id}/history/json":
        raise CardError("atcoder.historyUrl does not match atcoder.userId")

    topics = card.get("topics")
    if not isinstance(topics, dict):
        raise CardError("card.topics must be an object")
    algorithms = topics.get("algorithms")
    if not isinstance(algorithms, dict):
        raise CardError("topics.algorithms must be an object")
    _require_str(algorithms, "value", "topics.algorithms")

    languages = topics.get("languages")
    if not isinstance(languages, dict):
        raise CardError("topics.languages must be an object")
    _require_str(languages, "value", "topics.languages")
    chips = languages.get("chips")
    if (
        not isinstance(chips, list)
        or not chips
        or not all(isinstance(item, str) and item.strip() for item in chips)
    ):
        raise CardError("topics.languages.chips must be a non-empty string list")
    notes = languages.get("notes", [])
    if not isinstance(notes, list) or not all(
        isinstance(item, str) and item.strip() for item in notes
    ):
        raise CardError("topics.languages.notes must be a string list")

    problems = topics.get("favoriteProblems")
    if not isinstance(problems, list) or not problems:
        raise CardError("topics.favoriteProblems must be a non-empty list")
    for index, problem in enumerate(problems):
        if not isinstance(problem, dict):
            raise CardError(f"topics.favoriteProblems[{index}] must be an object")
        for key in ("id", "title"):
            _require_str(problem, key, f"topics.favoriteProblems[{index}]")
        validate_https_url(
            problem.get("url"), f"topics.favoriteProblems[{index}].url"
        )
    _require_str(topics, "message", "topics")

    links = card.get("links")
    if not isinstance(links, list) or not links:
        raise CardError("card.links must be a non-empty list")
    seen_ids: set[str] = set()
    for index, link in enumerate(links):
        if not isinstance(link, dict):
            raise CardError(f"card.links[{index}] must be an object")
        for key in ("id", "label", "handle", "icon"):
            _require_str(link, key, f"links[{index}]")
        if not LINK_ID_PATTERN.match(link["id"]):
            raise CardError(f"links[{index}].id is invalid: {link['id']!r}")
        if link["id"] in seen_ids:
            raise CardError(f"Duplicate link id: {link['id']}")
        seen_ids.add(link["id"])
        if link["icon"] not in ALLOWED_LINK_ICONS:
            raise CardError(f"links[{index}].icon is not allowed: {link['icon']!r}")
        validate_https_url(link.get("url"), f"links[{index}].url")

    return card


def validate_snapshot(snapshot: Any, card: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(snapshot, dict):
        raise CardError("data/atcoder.json must contain a JSON object")
    if snapshot.get("userId") != card["atcoder"]["userId"]:
        raise CardError("AtCoder snapshot userId does not match content/card.json")
    if snapshot.get("profileUrl") != card["atcoder"]["profileUrl"]:
        raise CardError("AtCoder snapshot profileUrl does not match content/card.json")
    if snapshot.get("source") != card["atcoder"]["historyUrl"]:
        raise CardError("AtCoder snapshot source does not match content/card.json")

    fetched_at = snapshot.get("fetchedAt")
    if not isinstance(fetched_at, str):
        raise CardError("AtCoder snapshot fetchedAt is missing")
    try:
        parsed_fetched = datetime.fromisoformat(fetched_at)
    except ValueError as exc:
        raise CardError(f"AtCoder snapshot fetchedAt is invalid: {fetched_at!r}") from exc
    if parsed_fetched.tzinfo is None:
        raise CardError("AtCoder snapshot fetchedAt must include a timezone")

    history = snapshot.get("history")
    if not isinstance(history, list) or not history:
        raise CardError("AtCoder snapshot history must be a non-empty list")

    previous_time: datetime | None = None
    for index, item in enumerate(history):
        where = f"history[{index}]"
        if not isinstance(item, dict):
            raise CardError(f"{where} must be an object")
        contest = item.get("contest")
        if not isinstance(contest, str) or not CONTEST_PATTERN.match(contest):
            raise CardError(f"{where}.contest is invalid: {contest!r}")
        date = item.get("date")
        if not isinstance(date, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
            raise CardError(f"{where}.date is invalid: {date!r}")
        start_time = item.get("startTime")
        if not isinstance(start_time, str):
            raise CardError(f"{where}.startTime is invalid: {start_time!r}")
        try:
            parsed_time = datetime.fromisoformat(start_time)
        except ValueError as exc:
            raise CardError(f"{where}.startTime is invalid: {start_time!r}") from exc
        if parsed_time.tzinfo is None:
            raise CardError(f"{where}.startTime must include a timezone")
        if parsed_time.astimezone(JST).strftime("%Y-%m-%d") != date:
            raise CardError(f"{where}.date does not match startTime")
        if previous_time is not None and parsed_time < previous_time:
            raise CardError("AtCoder snapshot history is not sorted by startTime")
        previous_time = parsed_time

        for key, minimum, maximum in (
            ("oldRating", 0, 10000),
            ("rating", 1, 10000),
            ("performance", -10000, 10000),
            ("place", 1, 10_000_000),
        ):
            value = item.get(key)
            if not is_int(value) or not (minimum <= value <= maximum):
                raise CardError(f"{where}.{key} is invalid: {value!r}")
        if item.get("diff") != item["rating"] - item["oldRating"]:
            raise CardError(f"{where}.diff does not match rating - oldRating")
        tier_for_rating(item["rating"])

    if snapshot.get("ratedMatches") != len(history):
        raise CardError("AtCoder snapshot ratedMatches does not match history length")
    if snapshot.get("latest") != history[-1]:
        raise CardError("AtCoder snapshot latest does not match the last history item")

    expected = rating_summary(history)
    for key in ("current", "highest"):
        actual = snapshot.get(key)
        if not isinstance(actual, dict):
            raise CardError(f"AtCoder snapshot {key} is missing")
        for field, value in expected[key].items():
            if actual.get(field) != value:
                raise CardError(
                    f"AtCoder snapshot {key}.{field} is stale or invalid: "
                    f"expected {value!r}, got {actual.get(field)!r}"
                )

    return snapshot


def rating_summary(history: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    def summary_for(item: dict[str, Any]) -> dict[str, Any]:
        tier, label = tier_for_rating(item["rating"])
        return {
            "rating": item["rating"],
            "tier": tier,
            "tierLabel": label,
            "date": item["date"],
            "contest": item["contest"],
        }

    current = summary_for(history[-1])
    highest_rating = max(item["rating"] for item in history)
    highest_item = next(item for item in history if item["rating"] == highest_rating)
    return {"current": current, "highest": summary_for(highest_item)}


def load_qr_svg(canonical_url: str) -> str:
    try:
        qr_svg = QR_SVG_PATH.read_text(encoding="utf-8").strip()
    except FileNotFoundError as exc:
        raise CardError(
            f"QR SVG not found at {QR_SVG_PATH}. "
            "Run: python scripts/generate_qr.py"
        ) from exc
    match = re.search(r'data-url="([^"]+)"', qr_svg)
    if not match or html.unescape(match.group(1)) != canonical_url:
        raise CardError(
            "assets/qr/page-url.svg is out of date with canonicalUrl. "
            "Run: python scripts/generate_qr.py"
        )
    if not qr_svg.startswith("<svg ") or not qr_svg.endswith("</svg>"):
        raise CardError("assets/qr/page-url.svg does not look like an SVG document")
    lower = qr_svg.lower()
    if "<script" in lower or "href=" in lower or "<image" in lower:
        raise CardError("Unexpected active content in QR SVG artifact")
    return qr_svg


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def fmt_date(value: str) -> str:
    return value.replace("-", ".")


def fmt_signed(value: int) -> str:
    if value == 0:
        return "±0"
    return f"{value:+d}"


def diff_class(value: int) -> str:
    if value > 0:
        return "is-up"
    if value < 0:
        return "is-down"
    return "is-flat"


def fmt_int(value: int) -> str:
    return f"{value:,}"


def fmt_fetched(value: str) -> str:
    parsed = datetime.fromisoformat(value).astimezone(JST)
    return parsed.strftime("%Y.%m.%d")


# ---------------------------------------------------------------------------
# HTML fragments
# ---------------------------------------------------------------------------


def render_hero_rating(card: dict[str, Any], snapshot: dict[str, Any]) -> str:
    current = snapshot["current"]
    return (
        f'<span class="rating-pill tier-{esc(current["tier"])}">'
        '<span class="rating-pill__label">Rate</span>'
        f'<span class="rating-pill__value">{current["rating"]}</span>'
        "</span>"
    )


def render_hero_pulse(snapshot: dict[str, Any]) -> str:
    points = snapshot["history"][-24:]
    if len(points) < 2:
        return ""
    ratings = [point["rating"] for point in points]
    low, high = min(ratings), max(ratings)
    span = max(1, high - low)
    width, height = 360.0, 200.0
    coordinates: list[tuple[float, float]] = []
    for index, rating in enumerate(ratings):
        x = index / (len(ratings) - 1) * width
        y = height - 14.0 - ((rating - low) / span) * (height - 48.0)
        coordinates.append((x, y))
    line = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in coordinates)
    area = f"{line} L{width:.1f} {height:.1f} L0 {height:.1f} Z"
    return (
        '<svg class="name-card__pulse" viewBox="0 0 360 200" '
        'preserveAspectRatio="none" aria-hidden="true" focusable="false">'
        "<defs>"
        '<linearGradient id="hero-pulse-line" x1="0" y1="0" x2="1" y2="0">'
        '<stop offset="0" stop-color="#8a7bd8" stop-opacity="0"/>'
        '<stop offset=".45" stop-color="#a99cf0" stop-opacity=".55"/>'
        '<stop offset="1" stop-color="#6fdc9b" stop-opacity=".9"/>'
        "</linearGradient>"
        '<linearGradient id="hero-pulse-fill" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#8a7bd8" stop-opacity=".22"/>'
        '<stop offset="1" stop-color="#8a7bd8" stop-opacity="0"/>'
        "</linearGradient>"
        "</defs>"
        f'<path d="{area}" fill="url(#hero-pulse-fill)"/>'
        f'<path d="{line}" fill="none" stroke="url(#hero-pulse-line)" '
        'stroke-width="2" vector-effect="non-scaling-stroke"/>'
        "</svg>"
    )


def render_rating_tiles(snapshot: dict[str, Any]) -> str:
    current = snapshot["current"]
    highest = snapshot["highest"]
    specs = (
        (
            "現在レート",
            "rating-tile--current",
            current,
            f'{fmt_date(current["date"])}・{current["contest"]}',
        ),
        (
            "最高レート",
            "rating-tile--highest",
            highest,
            f'{fmt_date(highest["date"])}・初達成',
        ),
    )
    tiles: list[str] = []
    for label, modifier, info, meta in specs:
        tier = esc(info["tier"])
        tiles.append(
            f'<div class="rating-tile {modifier} tier-{tier}">'
            '<div class="rating-tile__head">'
            f'<span class="rating-tile__label">{esc(label)}</span>'
            '<span class="tier-tag"><span class="tier-tag__dot" aria-hidden="true"></span>'
            f'{esc(info["tierLabel"])}</span>'
            "</div>"
            f'<div class="rating-badge"><span class="rating-badge__value">{info["rating"]}</span></div>'
            f'<p class="rating-tile__meta">{esc(meta)}</p>'
            "</div>"
        )
    return "\n".join(tiles)


def render_latest_perf(snapshot: dict[str, Any]) -> str:
    latest = snapshot["latest"]
    delta = latest["diff"]
    return (
        '<div class="latest-perf">'
        '<div class="latest-perf__lead">'
        '<span class="latest-perf__label">直近のパフォーマンス</span>'
        f'<span class="latest-perf__value">{latest["performance"]}</span>'
        "</div>"
        '<div class="latest-perf__facts">'
        f'<span class="fact-chip fact-chip--strong">{esc(latest["contest"])}</span>'
        f'<span class="fact-chip fact-chip--delta {diff_class(delta)}">'
        f'<span class="sr-only">前回比 </span>{fmt_signed(delta)}</span>'
        f'<span class="fact-chip">{fmt_int(latest["place"])}位</span>'
        f'<span class="fact-chip fact-chip--date"><time datetime="{esc(latest["date"])}">'
        f'{fmt_date(latest["date"])}</time></span>'
        "</div>"
        "</div>"
    )


def render_caption(latest: dict[str, Any]) -> str:
    delta = latest["diff"]
    return (
        '<span class="chart-caption__main">'
        f'<strong>{esc(latest["contest"])}</strong>'
        f'<span>{fmt_date(latest["date"])}</span>'
        "</span>"
        '<span class="chart-caption__stats">'
        f'<span>レート <strong>{latest["rating"]}</strong> '
        f'<span class="delta {diff_class(delta)}">{fmt_signed(delta)}</span></span>'
        f'<span>Perf <strong>{latest["performance"]}</strong></span>'
        f'<span>{fmt_int(latest["place"])}位</span>'
        "</span>"
    )


def render_results_rows(history: list[dict[str, Any]]) -> str:
    rows: list[str] = []
    for item in history[-10:][::-1]:
        tier, _label = tier_for_rating(item["rating"])
        rows.append(
            "<tr>"
            f'<td class="results__date"><time datetime="{esc(item["date"])}">'
            f'{fmt_date(item["date"])}</time></td>'
            f'<td class="results__contest">{esc(item["contest"])}</td>'
            f'<td class="results__num">{item["performance"]}</td>'
            f'<td class="results__rating"><span class="rating-inline tier-{tier}">'
            f'<span class="rating-inline__dot" aria-hidden="true"></span>{item["rating"]}</span>'
            f'<span class="delta {diff_class(item["diff"])}">{fmt_signed(item["diff"])}</span></td>'
            f'<td class="results__num">{fmt_int(item["place"])}</td>'
            "</tr>"
        )
    return "\n".join(rows)


def render_lang_chips(card: dict[str, Any]) -> str:
    chips = card["topics"]["languages"]["chips"]
    return "".join(f'<li class="lang-chip">{esc(chip)}</li>' for chip in chips)


def render_lang_notes(card: dict[str, Any]) -> str:
    notes = card["topics"]["languages"].get("notes", [])
    if not notes:
        return ""
    return "".join(f"<span>{esc(note)}</span>" for note in notes)


def render_problem_links(card: dict[str, Any]) -> str:
    items: list[str] = []
    for problem in card["topics"]["favoriteProblems"]:
        items.append(
            "<li>"
            f'<a class="problem-link" href="{esc(problem["url"])}" target="_blank" '
            'rel="noopener noreferrer">'
            f'<span class="problem-link__id">{esc(problem["id"])}</span>'
            f'<span class="problem-link__title">{esc(problem["title"])}</span>'
            '<span class="sr-only">（AtCoder、新しいタブで開く）</span>'
            '<svg class="icon problem-link__arrow" aria-hidden="true" focusable="false">'
            '<use href="#icon-arrow-up-right"></use></svg>'
            "</a>"
            "</li>"
        )
    return "\n".join(items)


def render_links(card: dict[str, Any]) -> str:
    items: list[str] = []
    for link in card["links"]:
        items.append(
            f'<a class="link-card link-card--{esc(link["id"])}" href="{esc(link["url"])}" '
            'target="_blank" rel="noopener noreferrer">'
            '<span class="link-card__top">'
            f'<span class="link-card__icon"><svg class="icon" aria-hidden="true" focusable="false">'
            f'<use href="#icon-{esc(link["icon"])}"></use></svg></span>'
            '<svg class="icon link-card__arrow" aria-hidden="true" focusable="false">'
            '<use href="#icon-arrow-up-right"></use></svg>'
            "</span>"
            '<span class="link-card__body">'
            f'<span class="link-card__label">{esc(link["label"])}</span>'
            f'<span class="link-card__handle">{esc(link["handle"])}</span>'
            '<span class="sr-only">（新しいタブで開く）</span>'
            "</span>"
            "</a>"
        )
    return "\n".join(items)


def build_jsonld(card: dict[str, Any], snapshot: dict[str, Any]) -> str:
    person = card["person"]
    canonical = card["canonicalUrl"]
    languages = [
        chip
        for chip in card["topics"]["languages"]["chips"]
        if chip not in {"C++", "JavaScript"}
    ]
    knows_about: list[str] = ["競技プログラミング", "グラフ問題"]
    for item in [*languages, "Androidアプリ開発", "Webアプリ開発"]:
        if item not in knows_about:
            knows_about.append(item)
    data = {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": person["name"],
        "alternateName": ["りの", "Rinopro", snapshot["userId"]],
        "url": canonical,
        "image": f'{canonical}{person["avatar"]}',
        "description": card["description"],
        "sameAs": [link["url"] for link in card["links"]],
        "knowsAbout": knows_about,
    }
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return raw.replace("<", "\\u003c").replace(">", "\\u003e")


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render_template(template: str, mapping: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in mapping:
            raise CardError(f"Unknown template placeholder: {{{{{key}}}}}")
        return mapping[key]

    rendered = PLACEHOLDER_PATTERN.sub(replace, template)
    leftovers = re.findall(r"\{\{[^}]*\}\}", rendered)
    if leftovers:
        raise CardError(f"Unreplaced template placeholders: {sorted(set(leftovers))}")
    return rendered


def build_index_html(
    card: dict[str, Any],
    snapshot: dict[str, Any],
    qr_svg: str,
    template: str,
) -> tuple[str, str]:
    jsonld = build_jsonld(card, snapshot)
    jsonld_hash = base64.b64encode(
        hashlib.sha256(jsonld.encode("utf-8")).digest()
    ).decode("ascii")

    current = snapshot["current"]
    canonical = card["canonicalUrl"]
    person = card["person"]
    topics = card["topics"]

    mapping: dict[str, str] = {
        "jsonld_sha": f"'sha256-{jsonld_hash}'",
        "jsonld": jsonld,
        "title": esc(card["title"]),
        "description": esc(card["description"]),
        "canonical_url": esc(canonical),
        "og_image_url": esc(f"{canonical}assets/og/ogp.png"),
        "og_image_alt": esc(
            f'{person["name"]}のデジタル名刺。{person["tagline"]}'
        ),
        "person_name": esc(person["name"]),
        "person_kana": esc(person["kana"]),
        "person_tagline": esc(person["tagline"]),
        "avatar_path": esc(person["avatar"]),
        "avatar_alt": esc(person["avatarAlt"]),
        "atcoder_profile_url": esc(card["atcoder"]["profileUrl"]),
        "atcoder_id": esc(card["atcoder"]["userId"]),
        "hero_rating_html": render_hero_rating(card, snapshot),
        "hero_pulse_svg": render_hero_pulse(snapshot),
        "rating_tiles_html": render_rating_tiles(snapshot),
        "latest_perf_html": render_latest_perf(snapshot),
        "chart_initial_caption_html": render_caption(snapshot["latest"]),
        "results_rows_html": render_results_rows(snapshot["history"]),
        "rated_count": str(snapshot["ratedMatches"]),
        "data_updated": fmt_fetched(snapshot["fetchedAt"]),
        "current_tier": esc(current["tier"]),
        "current_tier_label": esc(current["tierLabel"]),
        "current_rating": str(current["rating"]),
        "algo_value": esc(topics["algorithms"]["value"]),
        "lang_value": esc(topics["languages"]["value"]),
        "lang_chips_html": render_lang_chips(card),
        "lang_notes_html": render_lang_notes(card),
        "favorite_problems_html": render_problem_links(card),
        "message_value": esc(topics["message"]),
        "links_html": render_links(card),
        "qr_svg": qr_svg,
        "qr_url": esc(canonical),
    }
    index_html = render_template(template, mapping)
    return index_html, jsonld


def build_atcoder_js(snapshot: dict[str, Any]) -> str:
    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    return (
        "/* Generated by scripts/build.py from data/atcoder.json. Do not edit. */\n"
        f"window.RINO_CARD_ATCODER = {payload};\n"
    )


TEXT_PRECACHE_SUFFIXES = {".css", ".html", ".js", ".json", ".svg", ".webmanifest"}


def build_sw_js(sw_template: str, index_html: str, atcoder_js: str) -> str:
    digests: list[str] = []
    for rel in PRECACHE_FILES:
        if rel == "index.html":
            data = index_html.encode("utf-8")
        elif rel == "data/atcoder.js":
            data = atcoder_js.encode("utf-8")
        else:
            path = CARD_ROOT / rel
            if not path.is_file():
                raise CardError(f"Precache file is missing: {path}")
            if path.suffix.lower() in TEXT_PRECACHE_SUFFIXES:
                # Normalize CRLF/LF so the generated cache version is platform-independent.
                text = normalize_newlines(path.read_text(encoding="utf-8"))
                data = text.encode("utf-8")
            else:
                data = path.read_bytes()
        digests.append(f"{rel}:{hashlib.sha256(data).hexdigest()}")
    cache_version = hashlib.sha256("|".join(digests).encode("utf-8")).hexdigest()[:12]
    precache_urls = ["./"] + [f"./{rel}" for rel in PRECACHE_FILES]
    mapping = {
        "cache_version": cache_version,
        "precache_urls": json.dumps(precache_urls, ensure_ascii=False),
    }
    return render_template(sw_template, mapping)


def build_all() -> dict[str, bool]:
    card = validate_card(load_json(CARD_JSON_PATH))
    snapshot = validate_snapshot(load_json(ATCODER_JSON_PATH), card)
    qr_svg = load_qr_svg(card["canonicalUrl"])
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
        sw_template = SW_TEMPLATE_PATH.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise CardError(f"Template file not found: {exc.filename}") from exc

    index_html, _jsonld = build_index_html(card, snapshot, qr_svg, template)
    atcoder_js = build_atcoder_js(snapshot)
    sw_js = build_sw_js(sw_template, index_html, atcoder_js)

    results = {
        "data/atcoder.js": write_if_changed(ATCODER_JS_PATH, atcoder_js),
        "index.html": write_if_changed(INDEX_PATH, index_html),
        "sw.js": write_if_changed(SW_PATH, sw_js),
    }
    return results


def main() -> int:
    try:
        results = build_all()
    except CardError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    for path, changed in results.items():
        print(f"{path}: {'updated' if changed else 'unchanged'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
