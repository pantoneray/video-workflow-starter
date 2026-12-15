import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import visual_review_gate as vgate


def ffmpeg_exe():
    return os.environ.get("VIDEO_WORKFLOW_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_video(path, *, size="320x180", fps=30, duration=2):
    subprocess.run(
        [
            ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={size}:rate={fps}:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-y",
            str(path),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )


def make_slow_24fps_proxy(source, proxy, ssim_log):
    # Preserve every original 30fps frame at 0.8x playback speed -> 24fps, exact frame count match
    subprocess.run(
        [
            ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vf",
            "setpts=1.25*PTS",
            "-r",
            "24",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-y",
            str(proxy),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    ssim_log.write_text("n:1 Y:0.995 All:0.995\n", encoding="utf-8")


class VisualReviewGateTests(unittest.TestCase):
    def test_empty_manifest_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            m = base / "manifest.json"
            m.write_text(json.dumps({"items": []}), encoding="utf-8")
            res = vgate.run_gate(m, base / "reviews")
            self.assertEqual(res["status"], "blocked")
            self.assertEqual(res["reason"], "no_eligible_media")

    def test_continuous_playback_allows_non_16_9_and_blocks_dimension_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            portrait = base / "slice_portrait.mp4"
            make_video(portrait, size="240x320", fps=30, duration=2)
            digest = sha256(portrait)
            reviews = base / "reviews"
            reviews.mkdir()
            review_file = reviews / "item-p.json"
            review_data = {
                "item_id": "item-p",
                "video_sha256": digest,
                "expected_width": 240,
                "expected_height": 320,
                "status": "approved",
                "method": "continuous_playback",
                "reviewer": "human-reviewer",
                "reviewed_at": "2026-12-15T10:00:00+08:00",
                "evidence_ref": "manual-review-record",
                "unresolved_risks": [],
                "coverage_seconds": [0, 2.0],
            }
            review_file.write_text(json.dumps(review_data), encoding="utf-8")
            manifest = base / "manifest.json"
            manifest.write_text(json.dumps({"items": [{"item_id": "item-p", "video": str(portrait), "video_sha256": digest}]}), encoding="utf-8")

            res = vgate.run_gate(manifest, reviews)
            self.assertEqual(res["status"], "pass")
            self.assertEqual(res["items"][0]["width"], 240)
            self.assertEqual(res["items"][0]["height"], 320)

            # Reject if expected original slice dimensions do not match uploaded media
            review_data["expected_width"] = 320
            review_data["expected_height"] = 180
            review_file.write_text(json.dumps(review_data), encoding="utf-8")
            bad_dim = vgate.run_gate(manifest, reviews)
            self.assertEqual(bad_dim["status"], "blocked")
            self.assertEqual(bad_dim["items"][0]["reason"], "media_dimensions_mismatch_original_slice")

            # Reject sampled frames
            review_data["expected_width"] = 240
            review_data["expected_height"] = 320
            review_data["method"] = "sampled_frames"
            review_file.write_text(json.dumps(review_data), encoding="utf-8")
            bad_method = vgate.run_gate(manifest, reviews)
            self.assertEqual(bad_method["status"], "blocked")
            self.assertEqual(bad_method["items"][0]["reason"], "sampled_frames_are_not_continuous_review")

    def test_user_approved_proxy_and_model_full_motion_video_gates(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            source = base / "slice.mp4"
            proxy = base / "proxy_24fps.mp4"
            ssim_log = base / "ssim.log"
            make_video(source, size="320x180", fps=30, duration=2)
            make_slow_24fps_proxy(source, proxy, ssim_log)
            src_hash = sha256(source)
            proxy_hash = sha256(proxy)
            reviews = base / "reviews"
            reviews.mkdir()

            # 1) user_approved_proxy
            proxy_review = {
                "item_id": "item-u",
                "video_sha256": src_hash,
                "status": "approved",
                "method": "user_approved_proxy",
                "proxy_path": str(proxy),
                "proxy_sha256": proxy_hash,
                "user_decision": "approved",
                "correspondence_method": "full_frame_ssim",
                "ssim": 0.992,
                "reviewer": "human",
                "reviewed_at": "2026-12-15T10:00:00+08:00",
                "evidence_ref": "notion://review/u",
                "unresolved_risks": [],
                "coverage_seconds": [0, 2.0],
            }
            (reviews / "item-u.json").write_text(json.dumps(proxy_review), encoding="utf-8")
            manifest = base / "manifest.json"
            manifest.write_text(json.dumps({"items": [{"item_id": "item-u", "video": str(source), "video_sha256": src_hash}]}), encoding="utf-8")
            self.assertEqual(vgate.run_gate(manifest, reviews)["status"], "pass")

            # 2) model_full_motion_video with overlapping parts + optional negative control
            neg_video = base / "neg_bad.mp4"
            neg_video.write_bytes(b"neg")
            neg_verdict = base / "visual-review.json"
            neg_verdict.write_text(json.dumps({"status": "rejected", "reviewer": "user", "video_sha256": sha256(neg_video)}), encoding="utf-8")
            neg_ctrl = base / "negative_control.json"
            neg_ctrl.write_text(json.dumps({"asset_id": "neg-sample-01", "video": str(neg_video), "video_sha256": sha256(neg_video), "model_rejected": True}), encoding="utf-8")

            good_parsed = {
                "pass": True,
                "subject_only": True,
                "single_continuous_shot": True,
                "subject_complete": True,
                "natural_start": True,
                "natural_end": True,
                "burned_subtitles": False,
                "uncertain": False,
                "disqualifying_intervals": [],
                "aesthetic_score": 7,
            }
            part1_rev = {"input_fps": 24, "video_sha256": proxy_hash, "video_window": [0.0, 1.5], "actual_model": "vision-model-x", "parsed": good_parsed}
            part2_rev = {"input_fps": 24, "video_sha256": proxy_hash, "video_window": [1.0, 2.5], "actual_model": "vision-model-x", "parsed": good_parsed}
            cert = {
                "schema_version": "full-motion-parts-review/v1",
                "video_sha256": src_hash,
                "accepted": True,
                "human_approval_claimed": False,
                "proxy_path": str(proxy),
                "proxy_sha256": proxy_hash,
                "input_fps": 24,
                "review_playback_speed": 0.8,
                "original_media_speed": 1.0,
                "ssim": 0.992,
                "ssim_log": str(ssim_log),
                "ssim_log_sha256": sha256(ssim_log),
                "review": {"input_fps": 24, "video_sha256": proxy_hash, "actual_model": "vision-model-x", "parsed": good_parsed},
                "review_parts": [
                    {"start": 0.0, "end": 1.5, "review": part1_rev},
                    {"start": 1.0, "end": 2.5, "review": part2_rev},
                ],
                "negative_control": str(neg_ctrl),
                "negative_control_sha256": sha256(neg_ctrl),
            }
            cert_path = base / "cert.json"
            cert_path.write_text(json.dumps(cert), encoding="utf-8")
            model_review = {
                "item_id": "item-m",
                "video_path": str(source),
                "video_sha256": src_hash,
                "status": "approved",
                "method": "model_full_motion_video",
                "reviewer": "automated-full-motion-check",
                "reviewed_at": "2026-12-15T10:05:00+08:00",
                "evidence_ref": str(cert_path),
                "evidence_sha256": sha256(cert_path),
                "unresolved_risks": [],
                "coverage_seconds": [0, 2.0],
            }
            (reviews / "item-m.json").write_text(json.dumps(model_review), encoding="utf-8")
            manifest_m = base / "manifest_m.json"
            manifest_m.write_text(json.dumps({"items": [{"item_id": "item-m", "video": str(source), "video_sha256": src_hash}]}), encoding="utf-8")
            self.assertEqual(vgate.run_gate(manifest_m, reviews)["status"], "pass")

            # Missing tail window -> blocked
            cert_bad = dict(cert)
            cert_bad["review_parts"] = [{"start": 0.0, "end": 1.5, "review": part1_rev}]
            cert_path.write_text(json.dumps(cert_bad), encoding="utf-8")
            model_review["evidence_sha256"] = sha256(cert_path)
            (reviews / "item-m.json").write_text(json.dumps(model_review), encoding="utf-8")
            gap = vgate.run_gate(manifest_m, reviews)
            self.assertEqual(gap["status"], "blocked")
            self.assertEqual(gap["items"][0]["reason"], "full_motion_review_parts_incomplete")

            # Claiming human approval inside model certificate -> blocked
            cert_claim = dict(cert, human_approval_claimed=True)
            cert_path.write_text(json.dumps(cert_claim), encoding="utf-8")
            model_review["evidence_sha256"] = sha256(cert_path)
            (reviews / "item-m.json").write_text(json.dumps(model_review), encoding="utf-8")
            mislabelled = vgate.run_gate(manifest_m, reviews)
            self.assertEqual(mislabelled["status"], "blocked")
            self.assertEqual(mislabelled["items"][0]["reason"], "model_certificate_not_approved_or_mislabelled")


if __name__ == "__main__":
    unittest.main()
