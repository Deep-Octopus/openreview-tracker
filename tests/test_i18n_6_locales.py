"""Tests for unified 6-locale i18n across backend settings, notifications, reminders, and export."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import feishu_cards as fc
from app import feishu_worker as fw
from app import i18n
from app import milestone_reminders as mr
from app import notifiers
from app.monitor_web import Store, create_app
from app.rebuttal_export import build_rebuttal_markdown


CSRF = {"X-Monitor-Request": "1"}


def _sample_details():
    return {
        "paper": {
            "id": "Paper6L",
            "title": "Multilingual Review Tracking",
            "venue": "ICLR 2027",
            "authors": ["Alice", "Bob"],
            "keywords": ["LLM", "Evaluation"],
            "tldr": "Short summary.",
            "abstract": "Abstract body.",
        },
        "scores": [
            {
                "review_id": "R1",
                "reviewer": "Reviewer A1",
                "score": {"field": "rating", "normalized_field": "rating", "raw": "6: Weak Accept", "numeric": 6, "scale_max": 10},
                "confidence": "4: Confident",
                "confidence_numeric": 4,
                "dimensions": [],
                "author_reply_count": 1,
            }
        ],
        "score_summary": {"groups": [{"label": "Rating", "average": 6.0, "scale": 10, "count": 1}], "subscore_averages": []},
        "score_trajectories": {"R1": {"rating": {"changed": True, "values": [4, 6]}}},
        "notes": [
            {
                "id": "R1",
                "kind": "review",
                "title": "Official Review",
                "signatures": ["Reviewer A1"],
                "score": {"field": "rating", "normalized_field": "rating", "raw": "6: Weak Accept", "numeric": 6},
                "confidence": "4: Confident",
                "dimensions": [],
                "fields": [{"key": "summary", "label": "评审摘要", "value": "Solid work."}],
                "modified_at": 1700000000,
            },
            {
                "id": "D1",
                "kind": "decision",
                "title": "Paper Decision",
                "signatures": ["Program Chairs"],
                "rating": "Accept (Poster)",
                "fields": [{"key": "decision", "label": "决定", "value": "Accept"}],
                "modified_at": 1700001000,
            },
        ],
        "threads": [
            {
                "review_id": "R1",
                "kind": "review",
                "reviewer": "Reviewer A1",
                "nodes": [{"note_id": "R1", "parent_id": "Paper6L", "depth": 0}],
            }
        ],
        "general_discussion_ids": [],
        "unlinked_discussion_ids": [],
    }


class LocaleNormalizationTests(unittest.TestCase):
    def test_supported_six_locales_and_regional_variants(self):
        cases = {
            "zh-CN": "zh-CN",
            "zh_CN.UTF-8": "zh-CN",
            "zh-SG": "zh-CN",
            "zh-Hans": "zh-CN",
            "zh-Hans-CN": "zh-CN",
            "zh": "zh-CN",
            "zh-TW": "zh-TW",
            "zh_TW.UTF-8": "zh-TW",
            "zh-HK": "zh-TW",
            "zh-MO": "zh-TW",
            "zh-Hant": "zh-TW",
            "zh-Hant-TW": "zh-TW",
            "en": "en",
            "en-US": "en",
            "en_GB.UTF-8": "en",
            "ja": "ja",
            "ja-JP": "ja",
            "ja_JP.UTF-8": "ja",
            "ko": "ko",
            "ko-KR": "ko",
            "ko_KR.UTF-8": "ko",
            "de": "de",
            "de-DE": "de",
            "de-AT": "de",
            "de_DE.UTF-8@euro": "de",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(i18n.normalize_locale(raw), expected)

    def test_unsupported_locales_strictly_fallback_to_english(self):
        for unsupported in ("fr", "fr-FR", "es", "es-MX", "pt-BR", "ru-RU", "it-IT", "ar-SA", "C", "POSIX", "", None, "unknown-XX"):
            with self.subTest(unsupported=unsupported):
                self.assertEqual(i18n.normalize_locale(unsupported), "en")
                self.assertIsNone(i18n.match_supported_locale(unsupported))

    def test_detect_system_locale_uses_env_and_falls_back_to_english(self):
        with patch.dict(os.environ, {"LC_ALL": "fr_FR.UTF-8", "LANG": "zh_CN.UTF-8"}, clear=False):
            # LC_ALL has priority; unsupported fr_FR falls back to en (never Chinese)
            with patch.dict(os.environ, {"LC_MESSAGES": "", "LANGUAGE": "", "LANG": ""}):
                self.assertEqual(i18n.detect_system_locale(), "en")

        with patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANGUAGE": "es_ES:pt_BR", "LANG": "fr_FR.UTF-8"}):
            self.assertEqual(i18n.detect_system_locale(), "en")

        with patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANGUAGE": "", "LANG": "zh_HK.UTF-8"}):
            self.assertEqual(i18n.detect_system_locale(), "zh-TW")

        with patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANGUAGE": "", "LANG": "ja_JP.UTF-8"}):
            self.assertEqual(i18n.detect_system_locale(), "ja")

        with patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANGUAGE": "", "LANG": "ko_KR.UTF-8"}):
            self.assertEqual(i18n.detect_system_locale(), "ko")

        with patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANGUAGE": "", "LANG": "de_DE.UTF-8"}):
            self.assertEqual(i18n.detect_system_locale(), "de")

    def test_validate_locale_whitelist_and_legacy_zh(self):
        self.assertEqual(i18n.validate_locale("zh"), "zh-CN")
        for loc in i18n.SUPPORTED_LOCALES:
            self.assertEqual(i18n.validate_locale(loc), loc)
        for bad in ("fr", "es", "ru", "zh-XX", ""):
            with self.assertRaises(ValueError):
                i18n.validate_locale(bad)


class SixLocaleNotificationsAndExportTests(unittest.TestCase):
    def test_all_six_locales_render_cards_test_messages_reminders_and_rebuttal_export(self):
        old_snap = {
            "P1": {"id": "P1", "content": {"title": "Test Paper", "venueid": "ICLR.cc/2027/Conference"}},
            "R1": {
                "id": "R1",
                "replyto": "P1",
                "invitations": ["ICLR.cc/2027/Conference/-/Official_Review"],
                "signatures": ["ICLR.cc/2027/Conference/Reviewer_A"],
                "content": {"rating": {"value": "4: Borderline"}},
            },
        }
        new_snap = {
            "P1": {"id": "P1", "content": {"title": "Test Paper", "venueid": "ICLR.cc/2027/Conference"}},
            "R1": {
                "id": "R1",
                "replyto": "P1",
                "invitations": ["ICLR.cc/2027/Conference/-/Official_Review"],
                "signatures": ["ICLR.cc/2027/Conference/Reviewer_A"],
                "content": {"rating": {"value": "6: Weak accept"}},
            },
        }
        expected_snippets = {
            "zh-CN": ("评审评分更新", "监控已就绪", "通知渠道测试", "节点提醒", "## 1. 论文元信息"),
            "zh-TW": ("評審評分更新", "監控已就緒", "通知管道測試", "節點提醒", "## 1. 論文元資訊"),
            "en": ("Score Update", "Monitoring Ready", "Notification Channel Test", "Milestone Reminder", "## 1. Paper Metadata"),
            "ja": ("査読スコア更新", "監視準備完了", "通知チャネルテスト", "マイルストーン通知", "## 1. 論文メタ情報"),
            "ko": ("리뷰 점수 업데이트", "모니터링 준비 완료", "알림 채널 테스트", "일정 리마인더", "## 1. 논문 메타정보"),
            "de": ("Bewertungsupdate", "Überwachung bereit", "Kanaltest", "Meilenstein-Erinnerung", "## 1. Metadaten der Einreichung"),
        }

        details = _sample_details()
        for loc in i18n.SUPPORTED_LOCALES:
            s_score, s_base, s_test, s_mile, s_exp = expected_snippets[loc]
            with self.subTest(locale=loc):
                cards = fc.update_cards("P1", old_snap, new_snap, lang=loc)
                self.assertIn(s_score, cards[0]["header"]["title"]["content"])
                # Verify desktop event classification works across all 6 languages
                self.assertEqual(fw._classify_desktop_event_kind(old_snap, new_snap, cards), "score_change")
                # Verify event extractor recognizes score_change across all 6 languages
                ev = notifiers.extract_event_from_message(fc.encode_card(cards[0], lang=loc))
                self.assertEqual(ev["kind"], "score_change")
                self.assertEqual(ev.get("lang"), loc)

                bcard = fc.baseline_card("P1", new_snap, lang=loc)
                self.assertIn(s_base, bcard["header"]["title"]["content"])

                tmsg = notifiers.make_test_message("Lab Channel", lang=loc)
                tev = notifiers.extract_event_from_message(tmsg)
                self.assertIn(s_test, tev["title"])
                self.assertEqual(tev["lang"], loc)

                rcard = mr.reminder_card(
                    "P1",
                    {"title": "Test Paper", "venue": "ICLR 2027"},
                    {"label": "Rebuttal"},
                    {"key": "rebuttal", "label": "Rebuttal Deadline", "precision": "timestamp"},
                    1700000000.0,
                    1440,
                    lang=loc,
                )
                self.assertIn(s_mile, rcard["header"]["title"]["content"])

                exported = build_rebuttal_markdown(details, lang=loc)
                self.assertEqual(exported["lang"], loc)
                self.assertTrue(exported["filename"].endswith(f"-{loc}.md"))
                self.assertIn(s_exp, exported["markdown"])


class SettingsLanguageApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        app = create_app(str(self.data_dir))
        self.cm = TestClient(app)
        self.client = self.cm.__enter__()
        r = self.client.post("/api/setup", json={"password": "test-password-123"}, headers=CSRF)
        self.assertEqual(r.status_code, 200)

    def tearDown(self):
        self.cm.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_settings_language_save_legacy_zh_migration_and_export_default(self):
        # Save all 6 locales via PATCH /api/settings
        for loc in i18n.SUPPORTED_LOCALES:
            r = self.client.patch("/api/settings", json={"language": loc}, headers=CSRF)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["language"], loc)
            st = self.client.get("/api/state").json()
            self.assertEqual(st["language"], loc)
            self.assertEqual(st["effective_language"], loc)

        # Legacy "zh" maps transparently to "zh-CN"
        r_legacy = self.client.patch("/api/settings", json={"language": "zh"}, headers=CSRF)
        self.assertEqual(r_legacy.status_code, 200)
        self.assertEqual(r_legacy.json()["language"], "zh-CN")

        # Unsupported locale is rejected by settings whitelist
        r_bad = self.client.patch("/api/settings", json={"language": "fr"}, headers=CSRF)
        self.assertEqual(r_bad.status_code, 422)

        # Legacy "zh" already persisted on disk auto-migrates on Store reload
        store = Store(str(self.data_dir))
        store.data.setdefault("config", {})["language"] = "zh"
        store.save()
        reloaded = Store(str(self.data_dir))
        self.assertEqual(reloaded.data["config"]["language"], "zh-CN")

        # Set German and verify /api/monitors/{pid}/export uses configured German by default,
        # while ?lang=ja overrides it cleanly
        store.data["config"]["papers"] = ["P1"]
        store.data["config"]["paper_metadata"] = {"P1": {"id": "P1", "title": "Demo Paper", "venue": "ICLR 2027"}}
        store.data["config"]["language"] = "de"
        store.save()

        r_def = self.client.get("/api/monitors/P1/export")
        self.assertEqual(r_def.status_code, 200)
        self.assertEqual(r_def.json()["lang"], "de")
        self.assertIn("## 1. Metadaten der Einreichung", r_def.json()["markdown"])

        r_ovr = self.client.get("/api/monitors/P1/export?lang=ja")
        self.assertEqual(r_ovr.status_code, 200)
        self.assertEqual(r_ovr.json()["lang"], "ja")
        self.assertIn("## 1. 論文メタ情報", r_ovr.json()["markdown"])


if __name__ == "__main__":
    unittest.main()
