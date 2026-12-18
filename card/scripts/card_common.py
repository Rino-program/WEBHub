#!/usr/bin/env python3
"""Shared paths and helpers for the Rino-program digital name card."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

CARD_ROOT = Path(__file__).resolve().parents[1]
CONTENT_DIR = CARD_ROOT / "content"
DATA_DIR = CARD_ROOT / "data"
ASSETS_DIR = CARD_ROOT / "assets"
SCRIPTS_DIR = CARD_ROOT / "scripts"

CARD_JSON_PATH = CONTENT_DIR / "card.json"
TEMPLATE_PATH = CONTENT_DIR / "template.html"
SW_TEMPLATE_PATH = CONTENT_DIR / "sw.template.js"
ATCODER_JSON_PATH = DATA_DIR / "atcoder.json"
ATCODER_JS_PATH = DATA_DIR / "atcoder.js"
QR_SVG_PATH = ASSETS_DIR / "qr" / "page-url.svg"
INDEX_PATH = CARD_ROOT / "index.html"
SW_PATH = CARD_ROOT / "sw.js"

# AtCoder official rating colors, highest threshold first.
TIER_DEFS: tuple[tuple[int, str, str], ...] = (
    (2800, "red", "Red"),
    (2400, "orange", "Orange"),
    (2000, "yellow", "Yellow"),
    (1600, "blue", "Blue"),
    (1200, "cyan", "Cyan"),
    (800, "green", "Green"),
    (400, "brown", "Brown"),
    (0, "gray", "Gray"),
)
TIER_LABELS = {key: label for _threshold, key, label in TIER_DEFS}
TIER_KEYS = tuple(key for _threshold, key, _label in TIER_DEFS)

ALLOWED_LINK_ICONS = {"x", "github", "atcoder", "globe"}


class CardError(RuntimeError):
    """Raised when card content, data, or generated output is invalid."""


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def tier_for_rating(rating: int) -> tuple[str, str]:
    """Return (tier key, tier label) for a non-negative AtCoder rating."""
    if not is_int(rating) or rating < 0:
        raise CardError(f"Invalid rating value: {rating!r}")
    for threshold, key, label in TIER_DEFS:
        if rating >= threshold:
            return key, label
    raise CardError(f"Unknown rating tier for rating: {rating!r}")


def validate_https_url(value: Any, field: str = "url") -> str:
    if not isinstance(value, str) or not value:
        raise CardError(f"{field} must be a non-empty string")
    if value != value.strip() or any(ch.isspace() for ch in value):
        raise CardError(f"{field} contains whitespace: {value!r}")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise CardError(f"{field} must be an absolute https:// URL: {value!r}")
    if parsed.username or parsed.password:
        raise CardError(f"{field} must not contain credentials: {value!r}")
    return value


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CardError(f"Required file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise CardError(f"Invalid JSON in {path}: {exc}") from exc


def write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="") as handle:
            handle.write(content)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_if_changed(path: Path, content: str) -> bool:
    """Write content atomically; return True when the file changed."""
    try:
        if path.read_text(encoding="utf-8") == content:
            return False
    except FileNotFoundError:
        pass
    write_atomic(path, content)
    return True


def normalize_newlines(text: str) -> str:
    return re.sub(r"\r\n?", "\n", text)
