import unittest
from ocr import verdict


class Hosted(unittest.TestCase):
    def setUp(self):
        self.head = "b" * 40
        self.login = "review[bot]"
        self.status = dict(
            context="OCR / review",
            creator=dict(login=self.login),
            state="success",
            description="No findings reported · 3 reviewed · 1 excluded · 0 findings",
        )
        self.comment = dict(
            user=dict(login=self.login),
            body=f"""<!-- ocr-v1 app 3 {self.head} -->
Initial review · One follow-up available on new commits.
### Open Code Review · No findings reported
`{self.head[:12]}` · 3 reviewed · 1 excluded
0 new · 0 recurring · 0 no longer reported""",
        )

    def read(self):
        return verdict(
            "owner/app", 3, self.head, [self.status], [self.comment], self.login
        )

    def test_renamed_reviewer(self):
        self.comment["body"] = self.comment["body"].replace("Open Code Review", "sOCRates")
        self.assertEqual(self.read(), "clear")
        self.comment["body"] = self.comment["body"].replace("sOCRates", "Other")
        self.assertEqual(self.read(), "incomplete")

    def test_exact_publisher_and_head(self):
        self.assertEqual(self.read(), "clear")
        self.comment["user"]["login"] = "stranger"
        self.assertEqual(self.read(), "incomplete")
        self.comment["user"]["login"] = self.login
        self.head = "c" * 40
        self.assertEqual(self.read(), "incomplete")

    def test_status_alone_or_baseline_never_clears(self):
        self.status["context"] = "OCR / baseline"
        self.assertEqual(self.read(), "incomplete")
        self.status["context"] = "OCR / review"
        self.status["state"] = "error"
        self.assertEqual(self.read(), "incomplete")

    def test_requested_skip_is_neither_clear_nor_incomplete(self):
        self.status["description"] = "Skipped by the PR description"
        self.assertEqual(self.read(), "skipped")
        self.status["creator"]["login"] = "stranger"
        self.assertEqual(self.read(), "incomplete")

    def test_notice_is_never_a_verdict(self):
        self.comment["body"] = (
            "<!-- ocr-notice-v1 app 3 -->\n\n### Open Code Review · Not reviewed"
        )
        self.status["description"] = "Not reviewed · 64 reviewable files, limit 30"
        for state in ("error", "success"):
            self.status["state"] = state
            self.assertEqual(self.read(), "incomplete")

    def test_full_review_on_the_last_attempt(self):
        self.comment["body"] = self.comment["body"].replace(
            "One follow-up available on new commits.",
            "No follow-up remains for this PR.",
        )
        self.assertEqual(self.read(), "clear")
        self.comment["body"] = self.comment["body"].replace("No follow-up", "A follow-up")
        self.assertEqual(self.read(), "incomplete")

    def test_delta_findings(self):
        title = "New blockers in follow-up"
        self.comment["body"] = (
            self.comment["body"]
            .replace(
                "Initial review · One follow-up available on new commits.",
                f"Final review (2/2) · aaaaaaaaaaaa..{self.head[:12]} only. Earlier findings were not rechecked.",
            )
            .replace("No findings reported", title)
            .replace("0 new", "1 new")
        )
        self.assertEqual(self.read(), "incomplete")
        self.status["description"] = f"{title} · 3 reviewed · 1 excluded · 1 findings"
        self.assertEqual(self.read(), "delta-findings")
