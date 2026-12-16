import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("speech_plan", ROOT / "scripts/speech_plan.py")
speech = importlib.util.module_from_spec(spec); spec.loader.exec_module(speech)


class SpeechPlanTest(unittest.TestCase):
    def test_calibration_and_sentence_timing(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            text = base / "approved.txt"; text.write_text("Hello world.\nHow are you?\n")
            audio = base / "audio.wav"; audio.write_bytes(b"audio")
            clip = base / "clip.mp4"; clip.write_bytes(b"clip")
            with patch.object(speech, "duration", side_effect=[2.0, 2.0]):
                profile = speech.calibrate(text, audio, 2.0, "en-US", base / "profile.json")
                self.assertFalse(profile["approved"])
                with self.assertRaises(ValueError): speech.prepare(text, clip, base / "profile.json", base / "run")
                profile.update(approved=True, pause_seconds_between_cues=0.2,
                               max_duration_difference_seconds=0.3)
                (base / "profile.json").write_text(json.dumps(profile))
                result = speech.prepare(text, clip, base / "profile.json", base / "run")
            self.assertEqual(result["status"], "ready_for_review")
            self.assertEqual(result["cue_count"], 2)
            self.assertTrue((base / "run/planned-not-final.srt").is_file())
            self.assertEqual(speech.effective_count("A b! ٣"), 3)

    def test_mismatch_stops_before_subtitle(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d); text = base / "approved.txt"; text.write_text("Hello world.")
            clip = base / "clip.mp4"; clip.write_bytes(b"clip")
            profile = {"approved": True, "counting_rule": "unicode_alphanumeric_excluding_spaces_and_punctuation",
                       "target_effective_cpm": 100, "pause_seconds_between_cues": 0,
                       "max_duration_difference_seconds": 0.1}
            config = base / "profile.json"; config.write_text(json.dumps(profile))
            with patch.object(speech, "duration", return_value=20.0):
                result = speech.prepare(text, clip, config, base / "run")
            self.assertEqual(result["status"], "needs_better_clip_or_text_review")
            self.assertFalse((base / "run/planned-not-final.srt").exists())

    def test_single_cue_generation_boundaries_and_gate_linkage(self):
        import hashlib
        gate_spec = importlib.util.spec_from_file_location("speech_timing_gate", ROOT / "scripts/speech_timing_gate.py")
        gate = importlib.util.module_from_spec(gate_spec); gate_spec.loader.exec_module(gate)

        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            cfg = base / "video-config.json"
            cfg.write_text(json.dumps({"project_name": "demo"}), encoding="utf-8")
            # Save a profile with non-zero pause (1.0s) to verify single-cue keeps original config untouched
            speech.save_profile(
                cfg, "en-US", 120.0, "words_per_minute", 1.0, 0.5, "user supplied", voice_ref="voice-a"
            )
            loaded = speech.get_saved_profile(cfg, "en-US")
            self.assertEqual(loaded["state"], "loaded_saved_profile")
            profile_path = base / "profile.json"
            profile_path.write_text(json.dumps(loaded["profile"], ensure_ascii=False), encoding="utf-8")

            text = base / "approved.txt"
            text.write_text("One two\nthree four\n", encoding="utf-8")
            clip = base / "clip.mp4"
            clip.write_bytes(b"clip-bytes")

            # Negative and non-finite start_offset must be rejected
            for bad_offset in (-0.1, float("nan"), float("inf")):
                with self.assertRaises(ValueError):
                    speech.prepare(text, clip, profile_path, base / "bad-offset", single_cue=True, start_offset=bad_offset)

            # 4 words at 120 WPM = 2.0s; start 0.4s -> end 2.4s; clip 2.399s fails millisecond boundary
            with patch.object(speech, "duration", return_value=2.399):
                too_short = speech.prepare(text, clip, profile_path, base / "too-short", single_cue=True, start_offset=0.4)
            self.assertEqual(too_short["status"], "needs_better_clip_or_text_review")
            self.assertFalse(too_short["fits_within_clip"])
            self.assertFalse((base / "too-short/single-cue.srt").exists())

            # Clip 2.5s fits [0.4, 2.4] within 0.5s tolerance
            with patch.object(speech, "duration", return_value=2.5):
                ok = speech.prepare(text, clip, profile_path, base / "ok-single", single_cue=True, start_offset=0.4)
            self.assertEqual(ok["status"], "ready_for_review")
            self.assertEqual(ok["cue_mode"], "single_cue")
            self.assertEqual(ok["cue_count"], 1)
            self.assertEqual(ok["pause_seconds_used"], 0.0)
            srt_path = base / "ok-single/single-cue.srt"
            self.assertTrue(srt_path.is_file())
            self.assertIn("00:00:00,400 --> 00:00:02,400\nOne two three four\n", srt_path.read_text(encoding="utf-8"))

            # Original saved config still keeps pause_seconds_between_cues == 1.0
            saved_after = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertEqual(saved_after["speech_profiles"]["en-US"]["pause_seconds_between_cues"], 1.0)

            # End-to-end linkage with speech_timing_gate (prepare + upload phases)
            binding_template = json.loads((base / "ok-single/single-cue-timing-binding.json").read_text(encoding="utf-8"))
            self.assertEqual(binding_template["pause_seconds"], 0.0)
            merged_text = "One two three four"
            text_hash = hashlib.sha256(merged_text.encode("utf-8")).hexdigest()
            approval_path = base / "ok-single/rate-approval.json"
            approval_path.write_text(
                json.dumps({
                    "approved": True,
                    "source_ref": "user-once-rate",
                    "language": "en-US",
                    "voice_ref": "voice-a",
                    "rate_profile": binding_template["rate_profile"],
                }),
                encoding="utf-8",
            )
            copy_path = base / "ok-single/copy.json"
            copy_path.write_text(
                json.dumps([{"item_id": "item-1", "translation": merged_text, "translation_sha256": text_hash}]),
                encoding="utf-8",
            )
            timing_path = base / "ok-single/timing.json"
            timing_path.write_text(
                json.dumps({
                    "language": "en-US",
                    "items": [{
                        "item_id": "item-1",
                        "text_sha256": text_hash,
                        "voice_ref": binding_template["voice_ref"],
                        "srt_path": binding_template["srt_path"],
                        "srt_sha256": binding_template["srt_sha256"],
                        "basis": binding_template["basis"],
                        "rate_profile": binding_template["rate_profile"],
                        "pause_seconds": binding_template["pause_seconds"],
                        "approval_evidence": {
                            "path": "rate-approval.json",
                            "sha256": speech.sha(approval_path),
                        },
                    }],
                }),
                encoding="utf-8",
            )
            prep_res = gate.check_gate(copy_path, timing_path, language="en-US", phase="prepare")
            self.assertEqual(prep_res["status"], "pass")
            manifest_path = base / "ok-single/manifest.json"
            manifest_path.write_text(
                json.dumps({
                    "items": [{
                        "item_id": "item-1",
                        "translation_sha256": text_hash,
                        "subtitle": "single-cue.srt",
                        "subtitle_sha256": binding_template["srt_sha256"],
                        "duration_s": 2.5,
                    }]
                }),
                encoding="utf-8",
            )
            up_res = gate.check_gate(copy_path, timing_path, language="en-US", phase="upload", manifest_path=manifest_path)
            self.assertEqual(up_res["status"], "pass")

            # Missing approval_evidence must be rejected by speech_timing_gate
            no_approval_timing = base / "ok-single/timing-no-approval.json"
            no_approval_timing.write_text(
                json.dumps({
                    "language": "en-US",
                    "items": [{
                        "item_id": "item-1",
                        "text_sha256": text_hash,
                        "voice_ref": binding_template["voice_ref"],
                        "srt_path": binding_template["srt_path"],
                        "srt_sha256": binding_template["srt_sha256"],
                        "basis": binding_template["basis"],
                        "rate_profile": binding_template["rate_profile"],
                        "pause_seconds": binding_template["pause_seconds"],
                    }],
                }),
                encoding="utf-8",
            )
            blocked = gate.check_gate(copy_path, no_approval_timing, language="en-US", phase="prepare")
            self.assertEqual(blocked["status"], "blocked")

            # Calibrated profile (unicode_alphanumeric_excluding_spaces_and_punctuation) also passes single-cue -> gate prepare/upload
            cal_audio = base / "cal.wav"; cal_audio.write_bytes(b"audio")
            cal_text = base / "cal.txt"; cal_text.write_text("Hello world.\nHow are you?\n", encoding="utf-8")
            with patch.object(speech, "duration", return_value=2.0):
                cal_prof = speech.calibrate(cal_text, cal_audio, 2.0, "en-US", base / "cal-profile.json")
            cal_prof.update(approved=True, pause_seconds_between_cues=0.5, max_duration_difference_seconds=0.5)
            (base / "cal-profile.json").write_text(json.dumps(cal_prof), encoding="utf-8")
            with patch.object(speech, "duration", return_value=2.5):
                cal_prep = speech.prepare(cal_text, clip, base / "cal-profile.json", base / "cal-single", single_cue=True, start_offset=0.4)
            self.assertEqual(cal_prep["status"], "ready_for_review")
            cal_tpl = json.loads((base / "cal-single/single-cue-timing-binding.json").read_text(encoding="utf-8"))
            self.assertEqual(cal_tpl["rate_profile"]["counting_method"], "unicode_alphanumeric_excluding_spaces_and_punctuation")
            cal_merged = "Hello world. How are you?"
            cal_hash = hashlib.sha256(cal_merged.encode("utf-8")).hexdigest()
            cal_app = base / "cal-single/approval.json"
            cal_app.write_text(json.dumps({
                "approved": True,
                "source_ref": "calibrated-once",
                "language": "en-US",
                "voice_ref": cal_tpl["voice_ref"],
                "rate_profile": cal_tpl["rate_profile"],
            }), encoding="utf-8")
            cal_copy = base / "cal-single/copy.json"
            cal_copy.write_text(json.dumps([{"item_id": "cal-1", "translation": cal_merged, "translation_sha256": cal_hash}]), encoding="utf-8")
            cal_timing = base / "cal-single/timing.json"
            cal_timing.write_text(json.dumps({
                "language": "en-US",
                "items": [{
                    "item_id": "cal-1",
                    "text_sha256": cal_hash,
                    "voice_ref": cal_tpl["voice_ref"],
                    "srt_path": cal_tpl["srt_path"],
                    "srt_sha256": cal_tpl["srt_sha256"],
                    "basis": cal_tpl["basis"],
                    "rate_profile": cal_tpl["rate_profile"],
                    "pause_seconds": cal_tpl["pause_seconds"],
                    "approval_evidence": {"path": "approval.json", "sha256": speech.sha(cal_app)},
                }],
            }), encoding="utf-8")
            self.assertEqual(gate.check_gate(cal_copy, cal_timing, language="en-US", phase="prepare")["status"], "pass")
            cal_manifest = base / "cal-single/manifest.json"
            cal_manifest.write_text(json.dumps({
                "items": [{
                    "item_id": "cal-1",
                    "translation_sha256": cal_hash,
                    "subtitle": "single-cue.srt",
                    "subtitle_sha256": cal_tpl["srt_sha256"],
                    "duration_s": 2.5,
                }],
            }), encoding="utf-8")
            self.assertEqual(gate.check_gate(cal_copy, cal_timing, language="en-US", phase="upload", manifest_path=cal_manifest)["status"], "pass")


if __name__ == "__main__": unittest.main()
