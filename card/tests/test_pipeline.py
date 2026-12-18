#!/usr/bin/env python3
"""Pipeline and artifact checks for the Rino-program digital name card.

Run from the repository root (or anywhere):
    python card/tests/test_pipeline.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
import sys
import unittest
from pathlib import Path

CARD_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = CARD_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build  # noqa: E402
import generate_qr  # noqa: E402
import update_atcoder  # noqa: E402
from card_common import (  # noqa: E402
    ATCODER_JS_PATH,
    ATCODER_JSON_PATH,
    CARD_JSON_PATH,
    INDEX_PATH,
    QR_SVG_PATH,
    SW_PATH,
    SW_TEMPLATE_PATH,
    TEMPLATE_PATH,
    CardError,
    load_json,
    tier_for_rating,
    validate_https_url,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def raw_entry(
    *,
    contest: str,
    start_time: str,
    old_rating: int,
    new_rating: int,
    performance: int,
    place: int = 1000,
    is_rated: bool = True,
) -> dict:
    return {
        "IsRated": is_rated,
        "Place": place,
        "OldRating": old_rating,
        "NewRating": new_rating,
        "Performance": performance,
        "ContestScreenName": f"{contest}.contest.atcoder.jp",
        "StartTime": start_time,
    }


def make_snapshot(payload: list) -> dict:
    return update_atcoder.build_snapshot(
        payload,
        user_id="tester",
        profile_url="https://atcoder.jp/users/tester",
        source_url="https://atcoder.jp/users/tester/history/json",
        fetched_at="2026-01-02T03:04:05+09:00",
    )


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


class RatingTierTests(unittest.TestCase):
    def test_boundaries(self) -> None:
        expected = {
            0: ("gray", "Gray"),
            399: ("gray", "Gray"),
            400: ("brown", "Brown"),
            799: ("brown", "Brown"),
            800: ("green", "Green"),
            1199: ("green", "Green"),
            1200: ("cyan", "Cyan"),
            1599: ("cyan", "Cyan"),
            1600: ("blue", "Blue"),
            1999: ("blue", "Blue"),
            2000: ("yellow", "Yellow"),
            2399: ("yellow", "Yellow"),
            2400: ("orange", "Orange"),
            2799: ("orange", "Orange"),
            2800: ("red", "Red"),
            4200: ("red", "Red"),
        }
        for rating, tier in expected.items():
            with self.subTest(rating=rating):
                self.assertEqual(tier_for_rating(rating), tier)

    def test_invalid_values(self) -> None:
        for value in (-1, True, "800", 800.0, None):
            with self.subTest(value=value):
                with self.assertRaises(CardError):
                    tier_for_rating(value)  # type: ignore[arg-type]


class UrlValidationTests(unittest.TestCase):
    def test_accepts_https(self) -> None:
        self.assertEqual(
            validate_https_url("https://example.com/path", "test"),
            "https://example.com/path",
        )

    def test_rejects_non_https_or_malformed(self) -> None:
        for value in (
            "",
            "http://example.com",
            "javascript:alert(1)",
            "https://example.com/a b",
            " https://example.com",
            "https://user:pass@example.com",
            None,
            123,
        ):
            with self.subTest(value=value):
                with self.assertRaises(CardError):
                    validate_https_url(value, "test")

    def test_qr_canonical_url_rules(self) -> None:
        self.assertEqual(
            generate_qr.validate_canonical_url("https://example.com/card/"),
            "https://example.com/card/",
        )
        for bad in (
            "http://example.com/card/",
            "https://example.com/card",
            "https://example.com/card/?x=1",
            "https://example.com/card/#top",
        ):
            with self.subTest(value=bad):
                with self.assertRaises(CardError):
                    generate_qr.validate_canonical_url(bad)


# ---------------------------------------------------------------------------
# AtCoder snapshot extraction
# ---------------------------------------------------------------------------


class SnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = [
            # Deliberately out of chronological order, with an unrated contest.
            raw_entry(
                contest="abc300",
                start_time="2025-05-10T21:00:00+09:00",
                old_rating=0,
                new_rating=400,
                performance=612,
                place=5000,
            ),
            raw_entry(
                contest="abc301",
                start_time="2025-05-17T21:00:00+09:00",
                old_rating=400,
                new_rating=400,
                performance=0,
                is_rated=False,
            ),
            raw_entry(
                contest="abc305",
                start_time="2025-06-07T21:00:00+09:00",
                old_rating=500,
                new_rating=450,
                performance=-3,
                place=1234,
            ),
            raw_entry(
                contest="abc302",
                start_time="2025-05-24T21:00:00+09:00",
                old_rating=400,
                new_rating=520,
                performance=820,
                place=900,
            ),
            raw_entry(
                contest="arc001",
                start_time="2025-06-01T21:00:00+09:00",
                old_rating=520,
                new_rating=500,
                performance=430,
                place=2100,
            ),
        ]
        self.snapshot = make_snapshot(self.payload)

    def test_filters_unrated_and_sorts(self) -> None:
        history = self.snapshot["history"]
        self.assertEqual(
            [item["contest"] for item in history],
            ["ABC300", "ABC302", "ARC001", "ABC305"],
        )
        self.assertEqual(self.snapshot["ratedMatches"], 4)
        self.assertNotIn("ABC301", [item["contest"] for item in history])

    def test_derived_fields(self) -> None:
        history = self.snapshot["history"]
        self.assertEqual(history[0]["date"], "2025-05-10")
        self.assertEqual(history[0]["diff"], 400)
        self.assertEqual(history[3]["diff"], -50)
        self.assertEqual(history[3]["performance"], -3)
        self.assertEqual(history[3]["place"], 1234)
        self.assertEqual(history[3]["oldRating"], 500)
        self.assertEqual(history[3]["rating"], 450)

    def test_current_and_highest(self) -> None:
        self.assertEqual(
            self.snapshot["current"],
            {
                "rating": 450,
                "tier": "brown",
                "tierLabel": "Brown",
                "date": "2025-06-07",
                "contest": "ABC305",
            },
        )
        self.assertEqual(
            self.snapshot["highest"],
            {
                "rating": 520,
                "tier": "brown",
                "tierLabel": "Brown",
                "date": "2025-05-24",
                "contest": "ABC302",
            },
        )
        self.assertEqual(self.snapshot["latest"], self.snapshot["history"][-1])
        self.assertEqual(self.snapshot["fetchedAt"], "2026-01-02T03:04:05+09:00")

    def test_fingerprint_ignores_fetched_at(self) -> None:
        other = make_snapshot(self.payload)
        other["fetchedAt"] = "2030-12-31T23:59:59+09:00"
        self.assertEqual(
            update_atcoder.core_fingerprint(self.snapshot),
            update_atcoder.core_fingerprint(other),
        )
        changed = make_snapshot(self.payload)
        changed["history"][-1]["rating"] = 451
        self.assertNotEqual(
            update_atcoder.core_fingerprint(self.snapshot),
            update_atcoder.core_fingerprint(changed),
        )

    def test_real_snapshot_shape(self) -> None:
        card = build.validate_card(load_json(CARD_JSON_PATH))
        snapshot = build.validate_snapshot(load_json(ATCODER_JSON_PATH), card)
        self.assertEqual(snapshot["userId"], "yakiringo")
        self.assertEqual(snapshot["ratedMatches"], len(snapshot["history"]))
        self.assertGreaterEqual(len(snapshot["history"]), 1)
        self.assertEqual(snapshot["current"]["rating"], snapshot["history"][-1]["rating"])

    def test_invalid_payloads(self) -> None:
        cases = {
            "not a list": {},
            "no rated contests": [
                raw_entry(
                    contest="abc300",
                    start_time="2025-05-10T21:00:00+09:00",
                    old_rating=0,
                    new_rating=400,
                    performance=612,
                    is_rated=False,
                )
            ],
            "boolean rating": [
                raw_entry(
                    contest="abc300",
                    start_time="2025-05-10T21:00:00+09:00",
                    old_rating=0,
                    new_rating=True,
                    performance=612,
                )
            ],
            "string place": [
                raw_entry(
                    contest="abc300",
                    start_time="2025-05-10T21:00:00+09:00",
                    old_rating=0,
                    new_rating=400,
                    performance=612,
                    place="1",
                )
            ],
            "naive datetime": [
                raw_entry(
                    contest="abc300",
                    start_time="2025-05-10T21:00:00",
                    old_rating=0,
                    new_rating=400,
                    performance=612,
                )
            ],
            "bad contest screen name": [
                raw_entry(
                    contest="",
                    start_time="2025-05-10T21:00:00+09:00",
                    old_rating=0,
                    new_rating=400,
                    performance=612,
                )
            ],
            "negative performance is allowed but not huge": [
                raw_entry(
                    contest="abc300",
                    start_time="2025-05-10T21:00:00+09:00",
                    old_rating=0,
                    new_rating=400,
                    performance=999999,
                )
            ],
        }
        for name, payload in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(update_atcoder.UpdateError):
                    make_snapshot(payload)  # type: ignore[arg-type]

    def test_negative_performance_is_accepted(self) -> None:
        snapshot = make_snapshot([self.payload[2]])
        self.assertEqual(snapshot["latest"]["performance"], -3)
        self.assertEqual(snapshot["latest"]["diff"], -50)

    def test_is_rated_must_be_boolean(self) -> None:
        entry = raw_entry(
            contest="abc300",
            start_time="2025-05-10T21:00:00+09:00",
            old_rating=0,
            new_rating=400,
            performance=612,
        )
        entry["IsRated"] = 1
        with self.assertRaises(update_atcoder.UpdateError):
            make_snapshot([entry])


# ---------------------------------------------------------------------------
# Reproducible build + artifact checks
# ---------------------------------------------------------------------------


class ArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.card = build.validate_card(load_json(CARD_JSON_PATH))
        cls.snapshot = build.validate_snapshot(load_json(ATCODER_JSON_PATH), cls.card)
        cls.qr_svg = build.load_qr_svg(cls.card["canonicalUrl"])
        cls.template = TEMPLATE_PATH.read_text(encoding="utf-8")
        cls.sw_template = SW_TEMPLATE_PATH.read_text(encoding="utf-8")
        cls.index_html, cls.jsonld = build.build_index_html(
            cls.card, cls.snapshot, cls.qr_svg, cls.template
        )
        cls.atcoder_js = build.build_atcoder_js(cls.snapshot)
        cls.sw_js = build.build_sw_js(cls.sw_template, cls.index_html, cls.atcoder_js)

    def test_generated_files_are_in_sync(self) -> None:
        self.assertEqual(INDEX_PATH.read_text(encoding="utf-8"), self.index_html)
        self.assertEqual(ATCODER_JS_PATH.read_text(encoding="utf-8"), self.atcoder_js)
        self.assertEqual(SW_PATH.read_text(encoding="utf-8"), self.sw_js)

    def test_card_content_is_rendered(self) -> None:
        html = self.index_html
        for expected in (
            "Rino-program",
            "競プロ・Android/Webアプリ開発など",
            "グラフ問題",
            "Select from Subtrees",
            "Robot Factory",
            "Polyomino",
            "パソコン関係の事が大好きな高校二年生です！",
            "https://x.com/Rinoprogram",
            "https://github.com/Rino-program",
            "https://atcoder.jp/users/yakiringo",
            "https://rino-program.github.io/WEBHub",
            self.card["canonicalUrl"],
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, html)
        self.assertEqual(html.count('class="link-card '), 4)
        self.assertEqual(html.count('class="problem-link"'), 3)
        self.assertNotIn("{{", html)

    def test_atcoder_values_are_rendered(self) -> None:
        current = self.snapshot["current"]
        highest = self.snapshot["highest"]
        latest = self.snapshot["latest"]
        html = self.index_html
        self.assertGreaterEqual(html.count(f'>{current["rating"]}<'), 2)
        self.assertIn(f'tier-{current["tier"]}', html)
        self.assertIn(f'tier-{highest["tier"]}', html)
        self.assertIn(str(latest["performance"]), html)
        self.assertIn(f"{latest['place']:,}位", html)
        self.assertIn(f"{latest['contest']}", html)
        self.assertIn(f'Rated {self.snapshot["ratedMatches"]}回', html)

    def test_qr_is_inline_and_matches_canonical_url(self) -> None:
        html = self.index_html
        self.assertEqual(html.count('class="qr-svg"'), 1)
        self.assertIn('data-url="' + self.card["canonicalUrl"] + '"', html)
        self.assertIn("<title>このページのURL（", self.qr_svg)
        self.assertIn("<path", self.qr_svg)
        self.assertNotIn("[CDATA[", self.qr_svg)

    def test_csp_blocks_external_connections_and_hashes_jsonld(self) -> None:
        html = self.index_html
        csp_match = re.search(
            r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', html
        )
        self.assertIsNotNone(csp_match)
        csp = csp_match.group(1)
        self.assertIn("default-src 'self'", csp)
        self.assertIn("connect-src 'none'", csp)
        self.assertIn("script-src 'self'", csp)
        script_match = re.search(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL
        )
        self.assertIsNotNone(script_match)
        inline_jsonld = script_match.group(1)
        self.assertEqual(inline_jsonld, self.jsonld)
        digest = base64.b64encode(
            hashlib.sha256(inline_jsonld.encode("utf-8")).digest()
        ).decode("ascii")
        self.assertIn(f"'sha256-{digest}'", csp)
        parsed = json.loads(inline_jsonld)
        self.assertEqual(parsed["@type"], "Person")
        self.assertEqual(parsed["name"], "Rino-program")

    def test_no_remote_runtime_resources(self) -> None:
        html = self.index_html
        for pattern in (
            r'<script[^>]+src="https?://',
            r'<img[^>]+src="https?://',
            r'<link[^>]+rel="stylesheet"[^>]+href="https?://',
            r'<link[^>]+rel="preload"[^>]+href="https?://',
            r'<iframe[^>]+src=',
        ):
            with self.subTest(pattern=pattern):
                self.assertIsNone(re.search(pattern, html, re.IGNORECASE))
        app_js = (CARD_ROOT / "assets" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("fetch(", app_js)
        self.assertNotIn("XMLHttpRequest", app_js)

    def test_service_worker_precaches_every_runtime_file(self) -> None:
        sw = self.sw_js
        version_match = re.search(r'const CACHE_VERSION = "([0-9a-f]{12})";', sw)
        self.assertIsNotNone(version_match)
        self.assertIn("const PRECACHE_URLS = [", sw)
        for rel in (
            "./index.html",
            "./manifest.webmanifest",
            "./data/atcoder.js",
            "./assets/css/style.css",
            "./assets/js/app.js",
            "./assets/fonts/space-grotesk-latin.woff2",
            "./assets/fonts/jetbrains-mono-latin.woff2",
            "./assets/img/avatar.webp",
            "./assets/icons/icon-192.png",
            "./assets/icons/icon-512.png",
            "./assets/icons/icon-maskable-512.png",
            "./assets/icons/apple-touch-icon.png",
        ):
            with self.subTest(rel=rel):
                self.assertIn(f'"{rel}"', sw)
        self.assertNotIn("{{", sw)

    def test_atcoder_js_exposes_local_snapshot_without_fetch(self) -> None:
        js = self.atcoder_js
        self.assertTrue(js.startswith("/* Generated by scripts/build.py"))
        self.assertIn("window.RINO_CARD_ATCODER = ", js)
        payload = js.split("window.RINO_CARD_ATCODER = ", 1)[1].rstrip(";\n")
        parsed = json.loads(payload)
        self.assertEqual(parsed["ratedMatches"], self.snapshot["ratedMatches"])
        self.assertEqual(len(parsed["history"]), self.snapshot["ratedMatches"])
        self.assertNotIn("fetch(", js)

    def test_png_assets_exist_with_expected_dimensions(self) -> None:
        icon_specs = {
            "assets/icons/icon-192.png": (192, 192),
            "assets/icons/icon-512.png": (512, 512),
            "assets/icons/icon-maskable-512.png": (512, 512),
            "assets/icons/apple-touch-icon.png": (180, 180),
            "assets/og/ogp.png": (1200, 630),
        }
        for rel, (width, height) in icon_specs.items():
            with self.subTest(rel=rel):
                data = (CARD_ROOT / rel).read_bytes()
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                actual = struct.unpack(">II", data[16:24])
                self.assertEqual(actual, (width, height))

    def test_manifest_and_metadata(self) -> None:
        manifest = load_json(CARD_ROOT / "manifest.webmanifest")
        self.assertEqual(manifest["scope"], "./")
        self.assertEqual(manifest["start_url"], "./")
        self.assertEqual(manifest["display"], "standalone")
        purposes = {icon["purpose"] for icon in manifest["icons"]}
        self.assertEqual(purposes, {"any", "maskable"})
        for icon in manifest["icons"]:
            self.assertTrue((CARD_ROOT / icon["src"]).is_file(), icon["src"])
        self.assertIn(f'<link rel="canonical" href="{self.card["canonicalUrl"]}">', self.index_html)
        self.assertIn(
            f'<meta property="og:image" content="{self.card["canonicalUrl"]}assets/og/ogp.png">',
            self.index_html,
        )

    def test_qr_artifact_is_current(self) -> None:
        artifact = QR_SVG_PATH.read_text(encoding="utf-8")
        self.assertIn(f'data-url="{self.card["canonicalUrl"]}"', artifact)
        self.assertTrue(artifact.startswith("<svg "))
        self.assertNotIn("<script", artifact.lower())

    def test_no_unreplaced_placeholders_in_templates(self) -> None:
        rendered = self.index_html + self.sw_js
        self.assertIsNone(re.search(r"\{\{[^}]*\}\}", rendered))


if __name__ == "__main__":
    unittest.main(verbosity=2)
