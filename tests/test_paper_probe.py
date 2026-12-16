from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from app.paper_probe import metadata_from_note, probe, run
from app.openreview_sessions import RequestFailure


class PaperProbeTests(unittest.TestCase):
    def test_metadata_variants_and_track(self):
        info = metadata_from_note({"id": "p", "content": {"title": {"value": "A title"},
            "venueid": {"value": "AAAI.org/2027/Conference/AISI"}}})
        self.assertEqual(info["venue"], "AAAI 2027 AISI")
        info = metadata_from_note({"id": "p", "number": 7, "content": {"title": "Direct value"},
            "invitations": ["ICLR.cc/2026/Conference/-/Submission"]})
        self.assertEqual(info["venue"], "ICLR 2026")
        self.assertEqual(info["submission_number"], 7)
        self.assertEqual(metadata_from_note({"id": "p"})["venue"], "未识别会议")

    def test_real_sdk_note_and_full_forum_access_check(self):
        import openreview
        root = openreview.api.Note(id="paper", forum="paper", number=4,
                                  content={"title": {"value": "Visible title"}},
                                  domain="ICLR.cc/2026/Conference")
        with patch("app.openreview_sessions.ReadClient") as read_client_cls:
            client = read_client_cls.return_value
            client.get_note.return_value = root
            client.get_all_notes.return_value = [root]
            result = probe("paper")
            client.get_all_notes.assert_called_once_with(forum="paper")
            self.assertEqual(result["venue"], "ICLR 2026")
            self.assertEqual(result["visible_notes"], 1)
            client.get_all_notes.side_effect = RuntimeError("403 Forbidden")
            with self.assertRaises(RuntimeError):
                probe("paper")

    def test_probe_errors_are_classified_without_leaking_response_or_credentials(self):
        for message, status in [("403 password secret-token", 403), ("429 Too many requests", 429), ("404 not found", 404)]:
            output = io.StringIO()
            with patch("sys.argv", ["probe", "paper"]), patch("app.paper_probe.probe", side_effect=RuntimeError(message)), redirect_stdout(output):
                run()
            result = json.loads(output.getvalue())
            self.assertEqual(result["status"], status)
            self.assertNotIn("secret-token", output.getvalue())

    def test_structured_login_errors_are_not_misclassified_by_endpoint_name(self):
        for category, http_status, result_status in [
            ("mfa_required", 200, 428), ("client_version", 426, 426), ("network", None, 502), ("timeout", None, 504),
            ("upstream", 503, 502), ("authentication", 401, 401), ("rate_limit", 429, 429),
        ]:
            with self.subTest(category=category):
                output=io.StringIO()
                with patch("sys.argv",["probe","paper"]), patch("app.paper_probe.probe",
                        side_effect=RequestFailure(category,"/login",http_status)), redirect_stdout(output):
                    run()
                result=json.loads(output.getvalue())
                self.assertEqual(result["status"],result_status)
                self.assertEqual(result["error"]["category"],category)
                if category=="mfa_required":
                    self.assertIn("双因素验证",result["message"])
                    self.assertIn("账号管理",result["message"])


if __name__ == "__main__":
    unittest.main()
