import unittest

from app.paper_details import build_paper_details, note_kind, numeric_score, extract_score


class PaperDetailsTests(unittest.TestCase):
    def test_explicit_score_parsing_preserves_raw_values(self):
        for raw, number in [(0, 0), (4, 4), (4.5, 4.5), ("6: Weak accept", 6),
                            ("4 / 5: Good", 4), ("4.5 (Good)", 4.5), ("-1: Reject", -1),
                            ("Accept (8)", 8), ("4 out of 5", 4), ("Strong Accept", None),
                            ("N/A", None), (True, None), (float("inf"), None)]:
            with self.subTest(raw=raw):
                self.assertEqual(numeric_score(raw), number)
        score = extract_score({"rating": {"value": ""}, "overall_evaluation": {"value": 4}})
        self.assertEqual(score, {"field": "overall_evaluation", "label": "综合评价", "raw": 4, "numeric": 4})
        self.assertEqual(extract_score({"Overall Score": {"value": "7: Accept"}})["numeric"], 7)
        self.assertIsNone(extract_score({"rating": {"value": False}}))
        self.assertIsNone(extract_score({"summary": "Accept with a score of 7"}))

    def test_review_threads_follow_reply_relationships_across_multiple_rounds(self):
        snapshot = {"paper": {"id": "paper"}}
        for rid, reviewer, score in [("r1", "A", 4), ("r2", "B", 3)]:
            snapshot[rid] = {"id": rid, "replyto": "paper", "signatures": ["Venue/Reviewer_" + reviewer],
                             "invitations": ["Venue/-/Official_Review"],
                             "content": {"title": {"value": "Same review title"}, "overall_evaluation": {"value": score}}}
        for nid, parent, kind in [("author1", "r1", "Rebuttal"), ("followup", "author1", "Official_Comment"),
                                  ("author2", "followup", "Author_Response"), ("different", "r2", "Rebuttal")]:
            snapshot[nid] = {"id": nid, "replyto": parent, "invitations": ["Venue/-/" + kind], "content": {"comment": nid}}
        result = build_paper_details("paper", snapshot)
        threads = {thread["review_id"]: thread for thread in result["threads"]}
        self.assertEqual([n["note_id"] for n in threads["r1"]["nodes"]], ["r1", "author1", "followup", "author2"])
        self.assertEqual([n["depth"] for n in threads["r1"]["nodes"]], [0, 1, 2, 3])
        self.assertEqual(threads["r1"]["author_reply_count"], 2)
        self.assertEqual(threads["r1"]["reply_count"], 3)
        self.assertEqual([n["note_id"] for n in threads["r2"]["nodes"]], ["r2", "different"])
        self.assertEqual([row["score"]["numeric"] for row in result["scores"]], [4, 3])
        self.assertEqual(result["general_discussion_ids"], [])
        self.assertEqual(result["unlinked_discussion_ids"], [])

    def test_general_missing_parent_and_cyclic_discussions_are_not_guessed_into_threads(self):
        snapshot = {"paper": {"id": "paper"}, "r1": {"id": "r1", "replyto": "paper", "invitations": ["Venue/-/Official_Review"]}}
        for nid, parent in [("general", "paper"), ("missing", "invisible-review"), ("cycle-a", "cycle-b"), ("cycle-b", "cycle-a")]:
            snapshot[nid] = {"id": nid, "replyto": parent, "signatures": ["Venue/Reviewer_A"], "invitations": ["Venue/-/Official_Comment"]}
        result = build_paper_details("paper", snapshot)
        self.assertEqual(result["threads"][0]["reply_count"], 0)
        self.assertEqual(result["general_discussion_ids"], ["general"])
        self.assertEqual(set(result["unlinked_discussion_ids"]), {"missing", "cycle-a", "cycle-b"})

    def test_ai_review_threads_are_separate_from_official_score_rows(self):
        snapshot = {"paper": {"id": "paper"},
                    "human": {"id": "human", "invitations": ["Venue/-/Official_Review"], "content": {"rating": 6}},
                    "ai": {"id": "ai", "invitations": ["Venue/-/AI_Review"], "content": {"rating": 10}},
                    "reply": {"id": "reply", "replyto": "ai", "invitations": ["Venue/AI_Review/-/Author_Response"]}}
        result = build_paper_details("paper", snapshot)
        self.assertEqual([thread["kind"] for thread in result["threads"]], ["review", "ai_review"])
        self.assertEqual(result["threads"][1]["author_reply_count"], 1)
        self.assertEqual(len(result["scores"]), 1)
        self.assertEqual(result["scores"][0]["score"]["numeric"], 6)
        self.assertIsNone(result["paper_score"])

    def test_additional_rating_fields_and_paper_score_are_preserved(self):
        result = build_paper_details("paper", {
            "paper": {"id": "paper", "content": {"score": {"value": 3.5}}},
            "review": {"id": "review", "invitations": ["Venue/-/Official_Review"],
                       "content": {"rating": {"value": "6: Accept"}, "recommendation": {"value": "Accept"}, "confidence": "4: Confident"}}})
        self.assertEqual(result["paper_score"]["numeric"], 3.5)
        note = result["notes"][0]
        self.assertEqual(note["confidence_numeric"], 4)
        self.assertEqual(next(f for f in note["fields"] if f["key"] == "recommendation")["value"], "Accept")

    def test_nested_replies_are_not_classified_as_the_parent_review(self):
        for parent in ("Official_Review", "AI_Review"):
            for leaf in ("Rebuttal", "Author_Response"):
                self.assertEqual(note_kind({"invitations": [f"Venue/Paper1/{parent}/Reviewer_A/-/{leaf}"]}), "response")
            self.assertEqual(note_kind({"invitations": [f"Venue/Paper1/{parent}/-/Official_Comment"]}), "comment")
        self.assertEqual(note_kind({"invitations": ["Venue/Paper1/Official_Review/-/Meta_Review"]}), "meta_review")
        self.assertEqual(note_kind({"invitations": ["Venue/Paper1/-/Responsible_NLP_Checklist"]}), "other")

    def test_paper_fields_scores_review_types_and_parent_links(self):
        snapshot = {
            "paper": {"id": "paper", "content": {
                "title": {"value": "A title"}, "abstract": {"value": "Full abstract"},
                "authors": {"value": ["Anonymous"]}, "TLDR": {"value": "A short summary"},
                "primary_keyword": {"value": "sleep"}, "keywords": {"value": ["sleep", "signals"]},
                "pdf": {"value": "/pdf/file.pdf"}, "supplementary_material": {"value": "/attachment/file.zip"},
                "venueid": {"value": "AAAI.org/2027/Conference/AISI"},
                "self-declared_conflict_of_interest": {"value": "private admin field"}}},
            "r1": {"id": "r1", "invitations": ["Venue/-/Official_Review"], "replyto": "paper",
                   "signatures": ["Venue/Reviewer_A"], "mdate": 1700000000000,
                   "content": {"overall_evaluation": {"value": "7: Good"}, "confidence": {"value": 4},
                               "summary": {"value": "Full review"}, "ethical_considerations": {"value": False}}},
            "r2": {"id": "r2", "invitations": ["Venue/-/AI_Review"], "content": {"review": "AI feedback"}},
            "response": {"id": "response", "invitations": ["Venue/-/Rebuttal"], "replyto": "r1",
                         "content": {"rebuttal": {"value": "Author response"}}},
            "comment": {"id": "comment", "invitations": ["Venue/-/Official_Comment"], "content": {"comment": "Discussion"}},
            "meta": {"id": "meta", "invitations": ["Venue/-/Meta_Review"], "content": {"metareview": "Meta"}},
            "decision": {"id": "decision", "invitations": ["Venue/-/Decision"], "content": {"decision": "Accept"}},
        }
        result = build_paper_details("paper", snapshot, check={"last_success": 123, "failures": 0})
        self.assertEqual(result["paper"]["venue"], "AAAI 2027 AISI")
        self.assertEqual(result["paper"]["authors"], ["Anonymous"])
        self.assertEqual(result["paper"]["keywords"], ["sleep", "signals"])
        self.assertEqual(result["paper"]["pdf_url"], "https://openreview.net/pdf?id=paper")
        self.assertEqual(result["paper"]["supplements"], ["补充材料"])
        self.assertNotIn("self-declared_conflict_of_interest", result["paper"])
        self.assertEqual(result["counts"], {"review": 1, "ai_review": 1, "response": 1, "comment": 1, "decision": 1, "meta_review": 1, "other": 0})
        review = next(n for n in result["notes"] if n["id"] == "r1")
        self.assertEqual(review["rating"], "7: Good")
        self.assertEqual(review["confidence"], 4)
        self.assertEqual(review["modified_at"], 1700000000)
        self.assertEqual(review["signatures"], ["Reviewer A"])
        self.assertFalse(next(f for f in review["fields"] if f["key"] == "ethical_considerations")["value"])
        self.assertEqual(next(n for n in result["notes"] if n["id"] == "response")["parent_id"], "r1")

    def test_missing_snapshot_and_arbitrary_visible_content(self):
        result = build_paper_details("paper", {}, {"title": "Detected title", "venue": "ICLR 2027"})
        self.assertFalse(result["has_snapshot"])
        self.assertEqual(result["paper"]["title"], "Detected title")
        self.assertIsNone(result["paper"]["pdf_url"])
        self.assertEqual(result["notes"], [])
        text = "<script>alert('untrusted review')</script>\n" + "正文" * 6000
        result = build_paper_details("paper", {"paper": {"id": "paper"},
            "comment": {"id": "comment", "content": {"novel_field": {"value": text}}}})
        self.assertEqual(result["notes"][0]["fields"][0]["value"], text)
        self.assertEqual(result["notes"][0]["kind"], "other")


if __name__ == "__main__":
    unittest.main()
