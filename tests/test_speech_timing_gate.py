import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import speech_timing_gate as gate
import speech_plan


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def make_timing_fixture(base, *, item_id="item-01", text="Hello world one two", srt_body=None, srt_range="00:00:00,000 --> 00:00:03,000", rate=120, unit="words_per_minute", method="whitespace_tokens", pause=1.0, tolerance=0.2, duration_s=10.0, language="en-US", voice_ref="voice-1"):
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    text_hash = sha_bytes(text.encode("utf-8"))
    copy_path = base / "copy.json"
    copy_path.write_text(
        json.dumps([{"item_id": item_id, "translation": text, "translation_sha256": text_hash}], ensure_ascii=False),
        encoding="utf-8",
    )
    srt_text = srt_body if srt_body is not None else f"1\n{srt_range}\n{text}\n"
    srt_path = base / "subtitles" / f"{item_id}.srt"
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    srt_bytes = srt_text.encode("utf-8")
    srt_path.write_bytes(srt_bytes)
    srt_hash = sha_bytes(srt_bytes)

    profile = {
        "language": language,
        "voice_ref": voice_ref,
        "kind": "estimate",
        "value": rate,
        "unit": unit,
        "counting_method": method,
        "duration_tolerance_seconds": tolerance,
    }
    approval_path = base / "evidence" / "approval.json"
    approval_path.parent.mkdir(parents=True, exist_ok=True)
    approval_bytes = json.dumps(
        {
            "approved": True,
            "source_ref": "user:approved",
            "language": language,
            "voice_ref": voice_ref,
            "rate_profile": profile,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    approval_path.write_bytes(approval_bytes)

    timing_path = base / "timing.json"
    timing_path.write_text(
        json.dumps(
            {
                "language": language,
                "items": [
                    {
                        "item_id": item_id,
                        "text_sha256": text_hash,
                        "voice_ref": voice_ref,
                        "srt_path": f"subtitles/{item_id}.srt",
                        "srt_sha256": srt_hash,
                        "basis": "approved_language_voice_rate",
                        "rate_profile": profile,
                        "pause_seconds": pause,
                        "approval_evidence": {
                            "path": "evidence/approval.json",
                            "sha256": sha_bytes(approval_bytes),
                        },
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    manifest_path = base / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "item_id": item_id,
                        "translation_sha256": text_hash,
                        "subtitle": str(srt_path),
                        "subtitle_sha256": srt_hash,
                        "duration_s": duration_s,
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return copy_path, timing_path, manifest_path, srt_path


class SpeechTimingGateTests(unittest.TestCase):
    def test_valid_wpm_and_effective_cpm_pass_both_phases(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            # 4 words @ 120 WPM = 2.0s + 1.0s pause = 3.0s
            copy_p, timing_p, manifest_p, _ = make_timing_fixture(base)
            res_prep = gate.check_gate(copy_p, timing_p, language="en-US", phase="prepare")
            self.assertEqual(res_prep["status"], "pass")
            res_up = gate.check_gate(copy_p, timing_p, language="en-US", phase="upload", manifest_path=manifest_p)
            self.assertEqual(res_up["status"], "pass")
            self.assertEqual(res_up["items"][0]["count"], 4)

            # Effective chars/min (e.g. 12 chars @ 720 cpm = 1.0s + 1.0s pause = 2.0s)
            base2 = base / "eff"
            base2.mkdir()
            copy_p2, timing_p2, manifest_p2, _ = make_timing_fixture(
                base2,
                text="今天天气真好啊请看",
                srt_range="00:00:00,000 --> 00:00:01,750",
                rate=720,
                unit="effective_characters_per_minute",
                method="unicode_letters_and_decimal_digits",
                pause=1.0,
                tolerance=0.1,
                language="zh-CN",
            )
            res_eff = gate.check_gate(copy_p2, timing_p2, language="zh-CN", phase="upload", manifest_path=manifest_p2)
            self.assertEqual(res_eff["status"], "pass")
            self.assertEqual(res_eff["items"][0]["count"], 9)

    def test_blocks_full_clip_stretch_unit_mismatch_and_parentheses(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            # 45s stretched window for 4 words @ 120 WPM must be blocked
            c1, t1, _, _ = make_timing_fixture(base / "stretch", srt_range="00:00:00,000 --> 00:00:45,000")
            r1 = gate.check_gate(c1, t1, language="en-US", phase="prepare")
            self.assertEqual(r1["status"], "blocked")
            self.assertEqual(r1["items"][0]["error"], "speech_window_does_not_match_language_voice_rate")

            # Unit mismatch: whitespace_tokens paired with effective_characters_per_minute
            c2, t2, _, _ = make_timing_fixture(base / "unit", unit="effective_characters_per_minute", method="whitespace_tokens")
            r2 = gate.check_gate(c2, t2, language="en-US", phase="prepare")
            self.assertEqual(r2["status"], "blocked")
            self.assertEqual(r2["items"][0]["error"], "speech_rate_unit_mismatch")

            # Parenthetical gloss in spoken copy
            c3, t3, _, _ = make_timing_fixture(base / "parens", text="Hello (clarification) world", srt_range="00:00:00,000 --> 00:00:02,500")
            r3 = gate.check_gate(c3, t3, language="en-US", phase="prepare")
            self.assertEqual(r3["status"], "blocked")
            self.assertEqual(r3["items"][0]["error"], "parenthetical_gloss_in_spoken_copy")

            # Exceeding video picture duration on upload
            c4, t4, m4, _ = make_timing_fixture(base / "dur", duration_s=2.0)
            r4 = gate.check_gate(c4, t4, language="en-US", phase="upload", manifest_path=m4)
            self.assertEqual(r4["status"], "blocked")
            self.assertEqual(r4["items"][0]["error"], "speech_timing_exceeds_picture")

    def test_cli_non_zero_and_tampered_srt_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            c, t, m, srt = make_timing_fixture(base)
            srt.write_text("1\n00:00:00,000 --> 00:00:03,000\nTampered text\n", encoding="utf-8")
            receipt = base / "receipt.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/speech_timing_gate.py"),
                    "--copy", str(c),
                    "--timing", str(t),
                    "--language", "en-US",
                    "--phase", "upload",
                    "--manifest", str(m),
                    "--receipt", str(receipt),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 2)
            data = json.loads(receipt.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "blocked")
            self.assertEqual(data["items"][0]["error"], "speech_timing_srt_changed")

    def test_one_time_speech_profile_prompt_and_auto_load(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "video-config.json"
            cfg.write_text(json.dumps({"paths": {"output": d}, "language": "zh-CN"}), encoding="utf-8")
            first = speech_plan.get_saved_profile(cfg, "id-ID")
            self.assertEqual(first["state"], "needs_initial_rate")
            self.assertIn("填写", first["message"])

            saved = speech_plan.save_profile(
                cfg,
                "id-ID",
                125,
                "words_per_minute",
                1.0,
                0.2,
                "user confirmed default conversational rate",
            )
            self.assertEqual(saved["state"], "saved_profile")
            self.assertTrue(saved["profile"]["approved"])

            second = speech_plan.get_saved_profile(cfg, "id-id")
            self.assertEqual(second["state"], "loaded_saved_profile")
            self.assertEqual(second["profile"]["value"], 125.0)
            self.assertIn("已自动读取", second["notice"])

            # Saved profile can directly drive speech_plan.prepare via a temp profile file
            text = Path(d) / "copy.txt"
            text.write_text("Satu dua tiga empat lima.\n", encoding="utf-8")
            prof_file = Path(d) / "id-profile.json"
            prof_file.write_text(json.dumps(second["profile"]), encoding="utf-8")
            clip = Path(d) / "clip.mp4"
            clip.write_bytes(b"stub")
            orig_dur = speech_plan.duration
            try:
                speech_plan.duration = lambda _: 2.45
                prep = speech_plan.prepare(text, clip, prof_file, Path(d) / "prep-out")
            finally:
                speech_plan.duration = orig_dur
            self.assertEqual(prep["status"], "ready_for_review")
            self.assertEqual(prep["word_count"], 5)


if __name__ == "__main__":
    unittest.main()
