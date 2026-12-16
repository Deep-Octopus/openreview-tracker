"""Comprehensive tests for the universal multi-conference score parsing engine."""
import json
import logging
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app import feishu_cards as cards
from app import feishu_worker as worker
from app import paper_progress as progress
from app.monitor_web import create_app
from app.paper_details import build_paper_details, note_kind, summarize_snapshot_scores
from app.score_parser import (
    analyze_notes_scores,
    analyze_snapshot,
    classify_note_kind,
    extract_invitation_schema,
    extract_schemas_from_invitations,
    parse_scale_value,
)

HEADERS = {"X-Monitor-Request": "1"}
PASSWORD = "local-test-password"


def arr_invitation(iid="aclweb.org/ACL/ARR/2026/October/-/Official_Review"):
    return {
        "id": iid,
        "edit": {
            "note": {
                "content": {
                    "paper_summary": {"order": 1, "value": {"param": {"type": "string"}}},
                    "strengths": {"order": 2, "value": {"param": {"type": "string"}}},
                    "weaknesses": {"order": 3, "value": {"param": {"type": "string"}}},
                    "soundness": {
                        "order": 4,
                        "value": {
                            "param": {
                                "type": "string",
                                "enum": [
                                    "5 = Excellent: Fully sound.",
                                    "4.5 = Between strong and excellent",
                                    "4 = Strong: Sufficient support.",
                                    "3.5 = Between acceptable and strong",
                                    "3 = Acceptable",
                                    "2 = Poor",
                                    "1 = Very Poor",
                                ],
                            }
                        },
                    },
                    "excitement": {
                        "order": 5,
                        "value": {
                            "param": {
                                "type": "string",
                                "enum": [
                                    "5 = Transformative",
                                    "4 = Strong",
                                    "3.5 = Between ambivalent and strong",
                                    "3 = Ambivalent",
                                    "2 = Weak",
                                    "1 = Very weak",
                                ],
                            }
                        },
                    },
                    "overall_assessment": {
                        "order": 6,
                        "value": {
                            "param": {
                                "type": "string",
                                "enum": [
                                    "5 = Consider for Award: Exceptionally strong.",
                                    "4.5 = Borderline Award",
                                    "4 = Conference: Could be accepted.",
                                    "3.5 = Borderline Conference",
                                    "3 = Findings: Could be accepted to Findings.",
                                    "2.5 = Borderline Findings",
                                    "2 = Revisions Needed",
                                    "1.5 = Major Revisions Needed",
                                    "1 = Reject",
                                ],
                            }
                        },
                    },
                    "confidence": {
                        "order": 7,
                        "value": {
                            "param": {
                                "type": "string",
                                "enum": [
                                    "5 = Positive that my evaluation is correct.",
                                    "4 = Quite sure. I tried to check the important points carefully.",
                                    "3 = Pretty sure, but there's a chance I missed something.",
                                    "2 = Willing to defend my evaluation.",
                                    "1 = Not my area, or paper is very hard to understand.",
                                ],
                            }
                        },
                    },
                    "ethical_concerns": {
                        "order": 8,
                        "value": {"param": {"type": "string", "enum": ["Yes", "No"]}},
                    },
                    "needs_ethics_review": {
                        "order": 9,
                        "value": {"param": {"type": "string", "enum": ["Yes", "No"]}},
                    },
                    "best_paper_nomination": {
                        "order": 10,
                        "value": {"param": {"type": "string", "enum": ["Yes", "No"]}},
                    },
                }
            }
        },
    }


def arr_snapshot():
    return {
        "arr_paper": {
            "id": "arr_paper",
            "content": {
                "title": {"value": "Universal NLP Study"},
                "venueid": {"value": "aclweb.org/ACL/ARR/2026/October/Submission"},
            },
        },
        "r1": {
            "id": "r1",
            "replyto": "arr_paper",
            "invitations": ["aclweb.org/ACL/ARR/2026/October/Submission12/-/Official_Review"],
            "signatures": ["aclweb.org/ACL/ARR/2026/October/Submission12/Reviewer_A"],
            "content": {
                "overall_assessment": {"value": "4.5 = Borderline Award"},
                "soundness": {"value": "4 = Strong: Sufficient support."},
                "excitement": {"value": "4 = Strong"},
                "confidence": {"value": "4 = Quite sure. I tried to check the important points carefully."},
                "summary": {"value": "1. The paper proposes a strong method.\n2. Good results."},
            },
        },
        "r2": {
            "id": "r2",
            "replyto": "arr_paper",
            "invitations": ["aclweb.org/ACL/ARR/2026/October/Submission12/-/Official_Review"],
            "signatures": ["aclweb.org/ACL/ARR/2026/October/Submission12/Reviewer_B"],
            "content": {
                "overall_assessment": {"value": "3.5 = Borderline Conference"},
                "soundness": {"value": "3 = Acceptable"},
                "excitement": {"value": "3.5 = Between ambivalent and strong"},
                "confidence": {"value": "3 = Pretty sure, but there's a chance I missed something."},
            },
        },
        "meta1": {
            "id": "meta1",
            "replyto": "arr_paper",
            "invitations": ["aclweb.org/ACL/ARR/2026/October/Submission12/-/Meta_Review"],
            "signatures": ["aclweb.org/ACL/ARR/2026/October/Submission12/Action_Editor"],
            "content": {
                "overall_assessment": {"value": "4 = Conference: Ready for venue."},
                "metareview": {"value": "Solid contribution with clear ablations."},
            },
        },
    }


class ScaleParserTests(unittest.TestCase):
    def test_parse_scale_value_supports_arr_and_multiformat_scales(self):
        cases = [
            ("5 = Consider for Award: Exceptionally strong.", 5, None),
            ("4.5 = Borderline Award", 4.5, None),
            ("3.5 = Borderline Conference", 3.5, None),
            ("4 = Quite sure. I tried to check the important points carefully.", 4, None),
            ("4 ＝ Full-width equals", 4, None),
            ("6: Weak accept", 6, None),
            ("4 / 5: Good", 4, 5),
            ("4 out of 5", 4, 5),
            ("4.5 (Good)", 4.5, None),
            ("Weak Accept (6)", 6, None),
            ("Borderline [3.5]", 3.5, None),
            ("4. Strong Accept", 4, None),
            ("-1: Reject", -1, None),
            (0, 0, None),
            (3.5, 3.5, None),
        ]
        for raw, expected_num, expected_scale in cases:
            with self.subTest(raw=raw):
                parsed = parse_scale_value(raw, strict=True)
                self.assertEqual(parsed["numeric"], expected_num)
                self.assertEqual(parsed["explicit_scale"], expected_scale)

        # Space-only prefix requires strict=False (schema-confirmed scale).
        self.assertIsNone(parse_scale_value("4 Strong Accept", strict=True)["numeric"])
        self.assertEqual(parse_scale_value("4 Strong Accept", strict=False)["numeric"], 4)

    def test_parse_scale_value_rejects_dates_years_bools_and_prose(self):
        invalid = [
            True,
            False,
            float("nan"),
            float("inf"),
            float("-inf"),
            "2026-10-01",
            "2026/10/01",
            "2026-10-01T12:00:00Z",
            "10-01-2026",
            "2026",
            2026,
            1999,
            "ICLR (2026)",
            "09:00",
            "14:30:00 UTC",
            "1.2.3",
            "3-5",
            "1. The paper proposes a novel approach.\n2. Experiments confirm gains.",
            "1. The paper proposes a novel multimodal framework that evaluates extensively across twelve benchmarks with thorough ablations.",
            "Strong Accept",
            "N/A",
            None,
        ]
        for raw in invalid:
            with self.subTest(raw=raw):
                self.assertIsNone(parse_scale_value(raw, strict=True)["numeric"])


class NoteKindTests(unittest.TestCase):
    def test_generalized_review_variants_and_exclusions(self):
        for inv in (
            "Venue/-/Official_Review",
            "Venue/Paper1/-/Peer_Review",
            "Venue/Paper1/-/Blind_Review",
            "Venue/Paper1/-/Emergency_Review",
            "Venue/Paper1/-/Final_Review",
            "Venue/Paper1/-/Reviewer_Evaluation",
            "Venue/Paper1/-/Review",
            "Venue/Paper1/-/Official_Review1",
        ):
            with self.subTest(inv=inv):
                self.assertEqual(note_kind({"invitations": [inv]}), "review")

        for inv in (
            "Venue/Paper1/-/Ethics_Review",
            "Venue/Paper1/-/Ethical_Review",
            "Venue/Paper1/-/Review_Rating",
            "Venue/Paper1/-/Review_Revision",
            "Venue/Paper1/-/Official_Review_Acknowledgement",
            "Venue/Paper1/-/Responsible_NLP_Checklist",
        ):
            with self.subTest(inv=inv):
                self.assertEqual(note_kind({"invitations": [inv]}), "other")

        self.assertEqual(note_kind({"invitations": ["Venue/-/Area_Chair_Review"]}), "meta_review")
        self.assertEqual(note_kind({"invitations": ["Venue/-/MetaReview"]}), "meta_review")
        self.assertEqual(note_kind({"invitations": ["Venue/Official_Review/-/Author_Feedback"]}), "response")


class MultiConferenceScoreTests(unittest.TestCase):
    def test_arr_scores_work_with_schema_and_heuristic_and_keep_metareview_separate(self):
        snap = arr_snapshot()

        # Heuristic mode (no Invitation Schema cached).
        details_h = build_paper_details("arr_paper", snap)
        summary_h = details_h["score_summary"]
        self.assertEqual(summary_h["average"], 4.0)
        self.assertEqual(summary_h["scored_count"], 2)
        self.assertEqual(summary_h["review_count"], 2)
        self.assertEqual(summary_h["primary_field"], "overall_assessment")
        self.assertEqual(summary_h["primary_source"], "heuristic")
        sub_h = {s["field"]: s["average"] for s in summary_h["subscore_averages"]}
        self.assertEqual(sub_h, {"soundness": 3.5, "excitement": 3.75})
        # Meta-review is reported separately and NOT mixed into official reviewer average.
        self.assertEqual(len(details_h["meta_scores"]), 1)
        self.assertEqual(details_h["meta_scores"][0]["score"]["numeric"], 4)
        # ARR confidence is parsed numerically.
        r1 = next(n for n in details_h["notes"] if n["id"] == "r1")
        self.assertEqual(r1["confidence_numeric"], 4)

        # Schema mode: automatically derives scale_min=1, scale_max=5 from enum!
        schemas = extract_schemas_from_invitations([arr_invitation()])
        self.assertNotIn("ethical_concerns", schemas["review"])
        self.assertNotIn("needs_ethics_review", schemas["review"])
        self.assertNotIn("best_paper_nomination", schemas["review"])
        # Ensure sanitized schema does not leak full option descriptions.
        self.assertNotIn("Consider for Award", json.dumps(schemas))

        details_s = build_paper_details("arr_paper", snap, schemas=schemas)
        summary_s = details_s["score_summary"]
        self.assertEqual(summary_s["average"], 4.0)
        self.assertEqual(summary_s["scale"], 5)
        self.assertEqual(summary_s["primary_source"], "schema")
        self.assertEqual(summary_s["groups"][0]["scale"], 5)
        self.assertEqual(summary_s["groups"][0]["scale_min"], 1)
        sub_scales = {s["field"]: s["scale"] for s in summary_s["subscore_averages"]}
        self.assertEqual(sub_scales, {"soundness": 5, "excitement": 5})

    def test_iclr_and_neurips_and_icml_multidimensional_parsing(self):
        # ICLR: rating + soundness + presentation + contribution + confidence
        iclr = {
            "p": {"id": "p", "content": {"title": "ICLR Paper", "venueid": "ICLR.cc/2026/Conference"}},
            "r1": {
                "id": "r1", "replyto": "p", "invitations": ["ICLR.cc/2026/Conference/-/Official_Review"],
                "content": {
                    "rating": {"value": "8: accept, good paper"},
                    "soundness": {"value": "3: good"},
                    "presentation": {"value": "4: excellent"},
                    "contribution": {"value": "3: good"},
                    "confidence": {"value": "4: You are confident in your assessment"},
                },
            },
            "r2": {
                "id": "r2", "replyto": "p", "invitations": ["ICLR.cc/2026/Conference/-/Official_Review"],
                "content": {
                    "rating": {"value": "6: marginally above the acceptance threshold"},
                    "soundness": {"value": "3: good"},
                    "presentation": {"value": "2: fair"},
                    "contribution": {"value": "3: good"},
                    "confidence": {"value": "3: You are fairly confident"},
                },
            },
        }
        iclr_summary = summarize_snapshot_scores(iclr)
        self.assertEqual(iclr_summary["average"], 7.0)
        self.assertEqual({s["field"]: s["average"] for s in iclr_summary["subscore_averages"]},
                         {"soundness": 3.0, "presentation": 3.0, "contribution": 3.0})

        # NeurIPS: rating + quality + clarity + significance + originality + reviewer_confidence alias
        neurips = {
            "p": {"id": "p", "content": {"title": "NeurIPS Paper"}},
            "r1": {
                "id": "r1", "replyto": "p", "invitations": ["NeurIPS.cc/2026/Conference/-/Official_Review"],
                "content": {
                    "rating": {"value": 6},
                    "quality": {"value": "4: good"},
                    "clarity": {"value": "3: fair"},
                    "significance": {"value": "4: good"},
                    "originality": {"value": "3: fair"},
                    "reviewer_confidence": {"value": "4: Confident"},
                },
            },
        }
        n_details = build_paper_details("p", neurips)
        self.assertEqual(n_details["score_summary"]["average"], 6)
        self.assertEqual(n_details["notes"][0]["confidence_numeric"], 4)
        self.assertEqual(len(n_details["score_summary"]["subscore_averages"]), 4)

        # ICML: overall_recommendation + expertise alias
        icml = {
            "p": {"id": "p", "content": {"title": "ICML Paper"}},
            "r1": {
                "id": "r1", "replyto": "p", "invitations": ["ICML.cc/2026/Conference/-/Official_Review"],
                "content": {
                    "overall_recommendation": {"value": "4: Accept"},
                    "expertise": {"value": "5: Expert"},
                },
            },
        }
        icml_details = build_paper_details("p", icml)
        self.assertEqual(icml_details["score_summary"]["average"], 4)
        self.assertEqual(icml_details["notes"][0]["confidence_numeric"], 5)

    def test_pure_multiaxis_and_unknown_single_scale_venues(self):
        # Pure multi-axis venue (no overall score): primary stays None, subscores averaged.
        multiaxis = {
            "p": {"id": "p", "content": {"title": "Multi-axis Paper"}},
            "r1": {
                "id": "r1", "replyto": "p", "invitations": ["NewConf.org/2027/-/Peer_Review"],
                "content": {
                    "soundness": {"value": "4: Strong"},
                    "clarity": {"value": "3: Clear"},
                    "novelty": {"value": "5: Very novel"},
                    "confidence": {"value": "4: Confident"},
                },
            },
            "r2": {
                "id": "r2", "replyto": "p", "invitations": ["NewConf.org/2027/-/Peer_Review"],
                "content": {
                    "soundness": {"value": "2: Weak"},
                    "clarity": {"value": "3: Clear"},
                    "novelty": {"value": "3: Moderate"},
                    "confidence": {"value": "3: Fair"},
                },
            },
        }
        multi_summary = summarize_snapshot_scores(multiaxis)
        self.assertIsNone(multi_summary["average"])
        self.assertIsNone(multi_summary["primary_field"])
        self.assertEqual({s["field"]: s["average"] for s in multi_summary["subscore_averages"]},
                         {"soundness": 3.0, "clarity": 3.0, "novelty": 4.0})

        # Unknown novel venue with a single invented scale field (Tier 3 promotion).
        novel = {
            "p": {"id": "p", "content": {"title": "Novel Venue Paper"}},
            "r1": {
                "id": "r1", "replyto": "p", "invitations": ["FutureConf.org/2028/-/Blind_Review"],
                "content": {
                    "publication_readiness": {"value": "4 = Ready for publication"},
                    "confidence_score": {"value": "5 = Certain"},
                },
            },
            "r2": {
                "id": "r2", "replyto": "p", "invitations": ["FutureConf.org/2028/-/Blind_Review"],
                "content": {
                    "publication_readiness": {"value": "2 = Needs major work"},
                    "confidence_score": {"value": "4 = Sure"},
                },
            },
        }
        novel_summary = summarize_snapshot_scores(novel)
        self.assertEqual(novel_summary["primary_field"], "publication_readiness")
        self.assertEqual(novel_summary["average"], 3.0)

    def test_redacted_diagnostics_and_custom_venue_prefs_override(self):
        snap = {
            "p": {"id": "p", "content": {"title": "Text-only Review Paper"}},
            "r1": {
                "id": "r1", "replyto": "p", "invitations": ["Custom.org/2027/-/Official_Review"],
                "content": {
                    "editorial_verdict": {"value": "Top Tier Secret Comment Text"},
                    "summary": {"value": "Confidential review body should never appear in logs"},
                },
            },
        }
        with self.assertLogs("monitor", level=logging.INFO) as captured:
            details = build_paper_details("p", snap)
        joined_logs = "\n".join(captured.output)
        self.assertIn("Unrecognized numeric scores", joined_logs)
        self.assertIn("editorial_verdict", joined_logs)
        self.assertNotIn("Confidential review body", joined_logs)
        self.assertNotIn("Top Tier Secret", joined_logs)
        self.assertTrue(details["score_diagnostics"]["unrecognized_numeric_scores"])
        self.assertIn("editorial_verdict", [f["field"] for f in details["available_score_fields"]])

        # User override on ARR snapshot: promote soundness as primary and hide excitement.
        overridden = build_paper_details(
            "arr_paper",
            arr_snapshot(),
            venue_prefs={"primary_field": "soundness", "hidden_fields": ["excitement"]},
        )
        self.assertEqual(overridden["score_summary"]["primary_field"], "soundness")
        self.assertEqual(overridden["score_summary"]["primary_source"], "override")
        self.assertEqual(overridden["score_summary"]["average"], 3.5)
        sub_fields = [s["field"] for s in overridden["score_summary"]["subscore_averages"]]
        self.assertNotIn("excitement", sub_fields)
        self.assertIn("overall_assessment", sub_fields)
        # Hidden field remains visible in available_score_fields with hidden=True so UI can unhide it.
        exc_meta = next(f for f in overridden["available_score_fields"] if f["field"] == "excitement")
        self.assertTrue(exc_meta["hidden"])

    def test_feishu_cards_track_arr_primary_and_subscore_only_changes(self):
        before = arr_snapshot()
        after = json.loads(json.dumps(before))
        # Change only a subscore (soundness: 3 -> 4) without changing overall_assessment!
        after["r2"]["content"]["soundness"]["value"] = "4 = Strong: Sufficient support."
        card_pages = cards.update_cards("arr_paper", before, after, lang="zh-CN")
        text = json.dumps(card_pages, ensure_ascii=False)
        self.assertEqual(card_pages[0]["header"]["template"], "orange")
        self.assertIn("评审评分更新", text)
        self.assertIn("可靠性", text)
        self.assertIn("3 → 4", text)
        self.assertIn("↑ 1", text)
        # Ensure soundness isn't duplicated in generic content change block.
        self.assertEqual(text.count("3 → 4"), 1)

    def test_refresh_progress_caches_schemas_without_extra_api_calls_or_snapshot_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = worker.connect(str(Path(tmp) / "state.sqlite3"))
            try:
                client = MagicMock()
                root = MagicMock(domain="aclweb.org/ACL/ARR/2026/October")
                root.to_json.return_value = {"id": "arr_paper", "content": {}}
                client.get_all_invitations.return_value = [arr_invitation("aclweb.org/ACL/ARR/2026/October/Submission12/-/Official_Review")]
                client.get_invitations.return_value = [arr_invitation()]
                with patch("app.conference_schedules.refresh_shared"):
                    progress.refresh_progress(db, "arr_paper", client, root, now=1000.0)
                schemas = progress.load_score_schemas(db, "arr_paper", "aclweb.org/ACL/ARR/2026/October")
                self.assertIn("review", schemas)
                self.assertEqual(schemas["review"]["overall_assessment"]["scale_max"], 5)
                self.assertEqual(schemas["review"]["soundness"]["scale_max"], 5)
                self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)
            finally:
                db.close()

    def test_universal_score_parser_handles_arr_peer_review_and_excludes_ethics(self):
        notes = [
            {
                "id": "r1",
                "invitations": ["aclweb.org/ACL/ARR/2026/October/Submission12/-/Official_Review"],
                "content": arr_snapshot()["r1"]["content"],
            },
            {
                "id": "r2",
                "invitations": ["Venue/-/Peer_Review"],
                "content": {"overall_evaluation": {"value": "7: Accept"}, "reviewer_confidence": {"value": "4: Confident"}},
            },
            {
                "id": "ethics",
                "invitations": ["Venue/-/Ethics_Review"],
                "content": {"rating": {"value": "1"}},
            },
        ]
        review_notes = [n for n in notes if classify_note_kind(n) == "review"]
        self.assertEqual([n["id"] for n in review_notes], ["r1", "r2"])
        analysis = analyze_notes_scores(review_notes, pid="arr_paper", log_diagnostics=False)
        per_note = analysis["per_note"]
        self.assertEqual(per_note["r1"]["score"]["numeric"], 4.5)
        self.assertEqual(per_note["r1"]["confidence_numeric"], 4)
        r1_dims = {d["normalized_field"]: d["raw"] for d in per_note["r1"]["dimensions"]}
        self.assertIn("4 = Strong", r1_dims["soundness"])
        self.assertEqual(per_note["r2"]["score"]["numeric"], 7)
        self.assertEqual(per_note["r2"]["confidence_numeric"], 4)


class VenueScorePrefsApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.start_patch = patch("app.monitor_web.Supervisor.start")
        self.start = self.start_patch.start()
        self.app = create_app(self.tmp.name)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.start_patch.stop()
        self.tmp.cleanup()

    def test_venue_score_prefs_post_put_get_and_apply_to_state_and_details(self):
        self.assertEqual(self.client.get("/api/venues/score-prefs").status_code, 401)
        self.client.post("/api/setup", json={"password": PASSWORD}, headers=HEADERS)
        self.client.post("/api/settings", json={
            "papers": ["arr_paper"],
            "webhook": "https://open.feishu.cn/open-apis/bot/v2/hook/test-placeholder",
        }, headers=HEADERS)
        db = worker.connect(str(Path(self.tmp.name) / "monitor.sqlite3"))
        try:
            worker.observe(db, "arr_paper", arr_snapshot())
        finally:
            db.close()

        # Default ARR score works out of the box.
        state = self.client.get("/api/state").json()
        self.assertEqual(state["monitors"][0]["score_summary"]["average"], 4.0)
        self.assertEqual(state["monitors"][0]["score_summary"]["primary_field"], "overall_assessment")

        # Save override via POST without restarting worker.
        self.start.reset_mock()
        venue = "aclweb.org/ACL/ARR/2026/October"
        res = self.client.post("/api/venues/score-prefs", json={
            "venue_id": venue + "/Submission",
            "primary_field": "soundness",
            "hidden_fields": ["excitement"],
        }, headers=HEADERS)
        self.assertEqual(res.status_code, 200)
        self.start.assert_not_called()

        state = self.client.get("/api/state").json()
        details = self.client.get("/api/monitors/arr_paper/details").json()
        self.assertEqual(state["monitors"][0]["score_summary"], details["score_summary"])
        self.assertEqual(details["score_summary"]["primary_field"], "soundness")
        self.assertEqual(details["score_summary"]["average"], 3.5)
        self.assertEqual(details["score_prefs"], {"primary_field": "soundness", "hidden_fields": ["excitement"]})

        # Clear override via PUT.
        put_res = self.client.put(f"/api/venues/{venue}/score-prefs", json={
            "primary_field": None,
            "hidden_fields": [],
        }, headers=HEADERS)
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(self.client.get("/api/venues/score-prefs").json()["venue_score_prefs"], {})
        details_reset = self.client.get("/api/monitors/arr_paper/details").json()
        self.assertEqual(details_reset["score_summary"]["primary_field"], "overall_assessment")
        self.assertEqual(details_reset["score_summary"]["average"], 4.0)


if __name__ == "__main__":
    unittest.main()
