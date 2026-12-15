#!/usr/bin/env python3
"""Require full-motion visual review bound to the actual media; never infer approval."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

VERSION = "2.0.0"


class VisualReviewError(RuntimeError):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ffprobe_bin():
    explicit = os.environ.get("VIDEO_WORKFLOW_FFPROBE")
    if explicit:
        return explicit
    ffmpeg_env = os.environ.get("VIDEO_WORKFLOW_FFMPEG")
    if ffmpeg_env:
        sibling = Path(ffmpeg_env).expanduser().with_name("ffprobe")
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe") or "ffprobe"


def parse_fps(rate_text):
    text = str(rate_text or "").strip()
    if "/" in text:
        num, den = text.split("/", 1)
        den_val = float(den)
        if den_val == 0:
            return 0.0
        return float(num) / den_val
    return float(text)


def video_info(media):
    raw = subprocess.check_output(
        [
            ffprobe_bin(),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=r_frame_rate,nb_frames,width,height:format=duration",
            "-of",
            "json",
            str(media),
        ],
        timeout=30,
    )
    payload = json.loads(raw)
    stream = payload["streams"][0]
    stream["duration"] = float(payload["format"]["duration"])
    return stream


def valid_parsed_review(result, *, expected_fps, expected_proxy_sha, expected_window=None):
    if not isinstance(result, dict):
        return False
    if result.get("input_fps") != expected_fps or result.get("video_sha256") != expected_proxy_sha:
        return False
    if expected_window is not None and result.get("video_window") != expected_window:
        return False
    model_name = result.get("actual_model")
    if not isinstance(model_name, str) or not model_name.strip():
        return False
    parsed = result.get("parsed")
    if not isinstance(parsed, dict):
        return False
    subject_flag = parsed.get("subject_only") if "subject_only" in parsed else parsed.get("only_teacher")
    if subject_flag is not True:
        return False
    if "subject_only" in parsed and "only_teacher" in parsed and parsed["only_teacher"] is not True:
        return False
    required_true = ("pass", "single_continuous_shot", "subject_complete", "natural_start", "natural_end")
    if not all(parsed.get(key) is True for key in required_true):
        return False
    if parsed.get("burned_subtitles") is not False or parsed.get("uncertain") is not False:
        return False
    if parsed.get("disqualifying_intervals") != []:
        return False
    score = parsed.get("aesthetic_score")
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or score < 5:
        return False
    return True


def verify_model_full_motion(review, digest, source_info, fail):
    """A full-frame automated video review is distinct from sampled-frame approval."""
    path = Path(review.get("evidence_ref", ""))
    if not path.is_file():
        fail("model_certificate_missing")
    if sha256_file(path) != review.get("evidence_sha256"):
        fail("model_certificate_changed")
    try:
        cert = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        fail("model_certificate_unreadable")
    if (
        cert.get("schema_version") not in ("full-motion-model-review/v1", "full-motion-parts-review/v1")
        or cert.get("video_sha256") != digest
    ):
        fail("model_certificate_media_mismatch")
    if cert.get("accepted") is not True or cert.get("human_approval_claimed") is not False:
        fail("model_certificate_not_approved_or_mislabelled")
    proxy_path = Path(cert.get("proxy_path", ""))
    if not proxy_path.is_file() or sha256_file(proxy_path) != cert.get("proxy_sha256"):
        fail("model_proxy_binding_mismatch")
    input_fps = cert.get("input_fps")
    playback_speed = cert.get("review_playback_speed")
    orig_speed = cert.get("original_media_speed")
    if (
        isinstance(input_fps, bool)
        or not isinstance(input_fps, (int, float))
        or not 0 < input_fps <= 24
        or isinstance(playback_speed, bool)
        or not isinstance(playback_speed, (int, float))
        or not 0 < playback_speed <= 1.0
        or orig_speed != 1.0
    ):
        fail("model_full_frame_review_settings_mismatch")
    proxy_info = video_info(proxy_path)
    source_fps = parse_fps(source_info.get("r_frame_rate"))
    proxy_fps = parse_fps(proxy_info.get("r_frame_rate"))
    if source_fps <= 0 or proxy_fps <= 0 or abs(proxy_fps - input_fps) > 0.05:
        fail("model_review_frame_rate_mismatch")
    if abs(source_fps * playback_speed - input_fps) > 0.05:
        fail("model_review_frame_rate_mismatch")
    if not source_info.get("nb_frames") or not proxy_info.get("nb_frames"):
        fail("model_review_dropped_original_frames")
    if int(source_info["nb_frames"]) != int(proxy_info["nb_frames"]):
        fail("model_review_dropped_original_frames")
    if abs(source_info["width"] / source_info["height"] - proxy_info["width"] / proxy_info["height"]) > 0.002:
        fail("model_review_cropped_frame")
    log_path = Path(cert.get("ssim_log", ""))
    if not log_path.is_file() or sha256_file(log_path) != cert.get("ssim_log_sha256"):
        fail("model_review_correspondence_log_changed")
    ssim = cert.get("ssim")
    if isinstance(ssim, bool) or not isinstance(ssim, (float, int)) or not math.isfinite(ssim) or ssim < 0.98:
        fail("model_review_frame_correspondence_failed")
    if not valid_parsed_review(
        cert.get("review"), expected_fps=input_fps, expected_proxy_sha=cert["proxy_sha256"]
    ):
        fail("model_review_risks_or_provenance_missing")
    if cert["schema_version"] == "full-motion-parts-review/v1":
        parts = cert.get("review_parts")
        if not isinstance(parts, list) or not parts:
            fail("full_motion_review_parts_missing")
        covered = 0.0
        for part in parts:
            start, end = part.get("start"), part.get("end")
            if (
                isinstance(start, bool)
                or isinstance(end, bool)
                or not isinstance(start, (int, float))
                or not isinstance(end, (int, float))
                or not math.isfinite(start)
                or not math.isfinite(end)
                or start < 0
                or start > covered + 0.01
                or end <= covered
            ):
                fail("full_motion_review_coverage_gap")
            if not valid_parsed_review(
                part.get("review"),
                expected_fps=input_fps,
                expected_proxy_sha=cert["proxy_sha256"],
                expected_window=[start, end],
            ):
                fail("full_motion_review_part_not_passed")
            covered = end
        expected_proxy_duration = int(proxy_info["nb_frames"]) / proxy_fps
        if abs(covered - expected_proxy_duration) > 0.05:
            fail("full_motion_review_parts_incomplete")
    # Negative control calibration is optional in the open starter, strictly checked when provided.
    neg_ref = str(cert.get("negative_control") or "").strip()
    if neg_ref:
        neg = Path(neg_ref)
        if not neg.is_file() or sha256_file(neg) != cert.get("negative_control_sha256"):
            fail("model_negative_control_missing_or_changed")
        negative = json.loads(neg.read_text(encoding="utf-8"))
        if negative.get("model_rejected") is not True or not negative.get("video_sha256"):
            fail("model_negative_control_failed")
        rejection_path_raw = negative.get("user_rejection_path")
        rejection_path = (
            Path(rejection_path_raw)
            if rejection_path_raw
            else (Path(negative["video"]).with_name("visual-review.json") if negative.get("video") else None)
        )
        if rejection_path is not None:
            if not rejection_path.is_file():
                fail("model_negative_control_not_bound_to_user_rejection")
            verdict = json.loads(rejection_path.read_text(encoding="utf-8"))
            if (
                verdict.get("status") != "rejected"
                or verdict.get("reviewer") != "user"
                or verdict.get("video_sha256") != negative["video_sha256"]
            ):
                fail("model_negative_control_not_bound_to_user_rejection")


def require_visual_review(row, review_directory):
    item = row["item_id"]

    def fail(code):
        raise VisualReviewError(
            json.dumps({"stage": "visual_review_gate", "item_id": item, "status": "blocked", "reason": code})
        )

    media = Path(row["video"])
    if not media.is_file():
        fail("media_missing")
    digest = sha256_file(media)
    if digest != row.get("video_sha256"):
        fail("manifest_media_changed")
    record = Path(review_directory) / (item + ".json")
    if not record.is_file():
        fail("current_continuous_review_missing")
    try:
        review = json.loads(record.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        fail("review_record_unreadable")
    if review.get("item_id") != item or review.get("video_sha256") != digest:
        fail("review_media_binding_mismatch")
    if review.get("status") != "approved":
        fail("current_visual_review_not_approved")

    try:
        source_info = video_info(media)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        fail("media_probe_failed")

    expected_w = row.get("expected_width", review.get("expected_width", review.get("source_width")))
    expected_h = row.get("expected_height", review.get("expected_height", review.get("source_height")))
    if expected_w is not None or expected_h is not None:
        if expected_w is None or expected_h is None:
            fail("media_dimensions_mismatch_original_slice")
        if int(source_info["width"]) != int(expected_w) or int(source_info["height"]) != int(expected_h):
            fail("media_dimensions_mismatch_original_slice")

    method = review.get("method")
    if method == "user_approved_proxy":
        proxy = Path(review.get("proxy_path", ""))
        if not proxy.is_file() or sha256_file(proxy) != review.get("proxy_sha256"):
            fail("approved_proxy_binding_mismatch")
        if review.get("user_decision") != "approved" or review.get("correspondence_method") != "full_frame_ssim":
            fail("proxy_approval_or_correspondence_missing")
        ssim = review.get("ssim")
        if isinstance(ssim, bool) or not isinstance(ssim, (float, int)) or not math.isfinite(ssim) or ssim < 0.98:
            fail("proxy_correspondence_failed")
        proxy_info = video_info(proxy)
        if abs(source_info["width"] / source_info["height"] - proxy_info["width"] / proxy_info["height"]) > 0.002:
            fail("proxy_aspect_ratio_mismatch")
    elif method == "model_full_motion_video":
        if review.get("video_path"):
            try:
                if Path(review["video_path"]).resolve() != media.resolve():
                    fail("model_review_video_path_mismatch")
            except OSError:
                fail("model_review_video_path_mismatch")
        try:
            verify_model_full_motion(review, digest, source_info, fail)
        except VisualReviewError:
            raise
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            fail("model_certificate_invalid")
    elif method != "continuous_playback":
        fail("sampled_frames_are_not_continuous_review")

    if not all(review.get(k) for k in ("reviewer", "reviewed_at", "evidence_ref")):
        fail("review_evidence_missing")
    if review.get("unresolved_risks") != []:
        fail("unresolved_visual_risks")

    duration = source_info["duration"]
    coverage = review.get("coverage_seconds")
    if not isinstance(coverage, list) or len(coverage) != 2:
        fail("full_clip_coverage_missing")
    try:
        start, end = map(float, coverage)
    except (TypeError, ValueError):
        fail("coverage_invalid")
    if not all(map(math.isfinite, (start, end, duration))) or start != 0 or abs(end - duration) > 0.05:
        fail("review_does_not_cover_actual_full_clip")
    return {
        "item_id": item,
        "status": "pass",
        "method": method,
        "video_sha256": digest,
        "width": int(source_info["width"]),
        "height": int(source_info["height"]),
        "review_record": str(record),
        "duration_s": duration,
    }


def write_receipt(path, result):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            tmp_name = tmp.name
            json.dump(result, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
        os.replace(tmp_name, path)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            os.unlink(tmp_name)


def run_gate(manifest_path, reviews_dir):
    rows = json.loads(Path(manifest_path).read_text(encoding="utf-8"))["items"]
    if not rows:
        return {
            "gate_version": VERSION,
            "stage": "visual_review_gate",
            "status": "blocked",
            "reason": "no_eligible_media",
            "items": [],
            "remote_mutations": False,
        }
    results = []
    for row in rows:
        try:
            results.append(require_visual_review(row, reviews_dir))
        except VisualReviewError as exc:
            results.append(json.loads(str(exc)))
    return {
        "gate_version": VERSION,
        "stage": "visual_review_gate",
        "status": "pass" if all(r["status"] == "pass" for r in results) else "blocked",
        "items": results,
        "remote_mutations": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--reviews", required=True)
    parser.add_argument("--receipt", required=True)
    args = parser.parse_args()
    result = run_gate(args.manifest, args.reviews)
    write_receipt(args.receipt, result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
