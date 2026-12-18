#!/usr/bin/env python3
"""Generate the pre-rendered SVG QR code for the card's canonical URL.

Requires ``segno`` (see scripts/requirements.txt). The generated SVG is
committed under assets/qr/page-url.svg and later inlined into index.html by
scripts/build.py, so the browser never needs a QR library or a network request.
"""

from __future__ import annotations

import html
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from card_common import (  # noqa: E402
    CARD_JSON_PATH,
    QR_SVG_PATH,
    CardError,
    load_json,
    normalize_newlines,
    write_if_changed,
)

try:
    import segno
except ImportError:  # pragma: no cover - exercised manually
    segno = None  # type: ignore[assignment]


def validate_canonical_url(url: str) -> str:
    if not isinstance(url, str) or not url.startswith("https://"):
        raise CardError(f"canonicalUrl must be an https:// URL: {url!r}")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise CardError(f"canonicalUrl is not absolute: {url!r}")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise CardError("canonicalUrl must not contain a query, fragment, or credentials")
    if not parsed.path.endswith("/"):
        raise CardError("canonicalUrl should end with '/' (directory deployment URL)")
    if any(ch.isspace() for ch in url):
        raise CardError("canonicalUrl must not contain whitespace")
    return url


def make_qr_svg(url: str) -> str:
    """Return a standalone, self-contained SVG string for *url*."""
    validate_canonical_url(url)
    if segno is None:
        raise CardError(
            "segno is not installed. Run: python -m pip install -r scripts/requirements.txt"
        )

    qr = segno.make(url, error="m", micro=False, boost_error=False)
    raw = qr.svg_inline(
        border=4,
        dark="#161a2b",
        light="#ffffff",
        omitsize=True,
    )
    raw = normalize_newlines(raw).strip()

    view_box = re.search(r'viewBox="([^"]+)"', raw)
    if not view_box:
        raise CardError("Unexpected segno SVG output: viewBox missing")

    title = f"このページのURL（{url}）のQRコード"
    escaped_url = html.escape(url, quote=True)
    escaped_title = html.escape(title, quote=True)

    start_tag = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="{view_box.group(1)}" class="qr-svg" '
        f'data-url="{escaped_url}" '
        f'data-qr-version="{qr.version}" data-qr-error="{qr.error}" '
        f'role="img" aria-label="{escaped_title}" shape-rendering="crispEdges">'
    )
    body = re.sub(r"^<svg\b[^>]*>", start_tag, raw, count=1)
    if body == raw:
        raise CardError("Unexpected segno SVG output: <svg> tag not found")
    open_end = body.find(">") + 1
    close_index = body.rfind("</svg>")
    if open_end <= 0 or close_index == -1:
        raise CardError("Unexpected segno SVG output: <svg> structure is incomplete")
    # <title> must come before the paths so assistive tech announces it first.
    body = body[:open_end] + f"<title>{html.escape(title)}</title>" + body[open_end:]
    return body.strip() + "\n"


def main() -> int:
    try:
        card = load_json(CARD_JSON_PATH)
        url = validate_canonical_url(card.get("canonicalUrl", ""))
        svg = make_qr_svg(url)
        changed = write_if_changed(QR_SVG_PATH, svg)
        state = "updated" if changed else "already up to date"
        print(f"QR SVG {state}: {QR_SVG_PATH} ({len(svg)} bytes) -> {url}")
        return 0
    except CardError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
