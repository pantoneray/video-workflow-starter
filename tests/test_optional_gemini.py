import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import translation_review as tr


class OptionalGeminiTests(unittest.TestCase):
    def test_lightweight_mode_without_gemini_or_external_keys(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            source_path = base / "source.json"
            draft_path = base / "draft.txt"
            out_path = base / "v1.json"
            source_path.write_text(
                json.dumps({"original_exact": "先把当下做好。", "file": "book.md", "locator": "line 1"}, ensure_ascii=False),
                encoding="utf-8",
            )
            draft_path.write_text("Focus on doing the present well.", encoding="utf-8")

            env = dict(os.environ)
            env.pop("GEMINI_API_KEY", None)
            env.pop("GOOGLE_TRANSLATE_API_KEY", None)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/translation_review.py"),
                    "create",
                    "--source", str(source_path),
                    "--language", "en-US",
                    "--draft", str(draft_path),
                    "--draft-author", "Codex",
                    "--no-gemini",
                    "--skip-backtranslation",
                    "--out", str(out_path),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            version = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(version["review_mode"], "lightweight_no_gemini")
            self.assertEqual(version["models"]["translation"], "Codex")
            self.assertEqual(version["models"]["review"], "self_check_only_gemini_skipped")
            self.assertEqual(version["models"]["backtranslation"], "skipped_by_user")

            # Human approval succeeds in lightweight mode without Gemini fields
            decision = tr.human_decision(version, "reviewer", "approve", "自然准确")
            verified = tr.verify_approval(version, decision)
            self.assertTrue(verified["approved"])

    def test_lightweight_mode_blocks_parenthetical_gloss_on_approve(self):
        source = {"original_exact": "测试原文", "file": "book.md", "locator": "line 2"}
        v = tr.create_lightweight(
            source,
            "id-ID",
            "Kalimat contoh (penjelasan tambahan).",
            draft_author="Codex",
            skip_backtranslation=True,
        )
        self.assertTrue(v["self_check_warnings"])
        with self.assertRaisesRegex(ValueError, "括号解释"):
            tr.human_decision(v, "reviewer", "approve", "尝试通过")

    def test_lightweight_mode_with_google_backtranslation(self):
        source = {"original_exact": "每天保持觉察。", "file": "book.md", "locator": "line 3"}
        v = tr.create_lightweight(
            source,
            "en-US",
            "Stay mindful each day.",
            draft_author="Codex",
            backtranslation_call=lambda t, lang: {"text": "每天保持正念。", "provider": "google_translate"},
        )
        self.assertEqual(v["review_mode"], "lightweight_no_gemini")
        self.assertEqual(v["models"]["backtranslation"], "google-translate-nmt")
        self.assertEqual(v["blind_backtranslation"], "每天保持正念。")
        decision = tr.human_decision(v, "reviewer", "approve", "核对一致")
        self.assertTrue(tr.verify_approval(v, decision)["approved"])

    def test_gemini_fallback_models_on_429_rate_limit(self):
        called_urls = []

        class FakeResp:
            def __init__(self, payload):
                self.raw = json.dumps(payload).encode("utf-8")

            def read(self):
                return self.raw

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_opener(req, timeout=90):
            called_urls.append(req.full_url)
            if "primary-model" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(b"{}"))
            return FakeResp({"candidates": [{"content": {"parts": [{"text": json.dumps({"items": [{"id": "1", "translation": "ok"}]})}]}}]})

        old_key = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = "test-key"
        try:
            res = tr.gemini_json(
                "prompt",
                "primary-model",
                fallback_models=["fallback-model"],
                opener=fake_opener,
                sleep=lambda _: None,
            )
        finally:
            if old_key is None:
                os.environ.pop("GEMINI_API_KEY", None)
            else:
                os.environ["GEMINI_API_KEY"] = old_key
        self.assertEqual(res["items"][0]["translation"], "ok")
        self.assertEqual(res["_actual_model"], "fallback-model")
        self.assertEqual(len(called_urls), 2)


if __name__ == "__main__":
    unittest.main()
