#!/usr/bin/env python3
"""Calibrate or manage per-language speech rates and pre-HeyGen timing drafts.

Each non-empty line of the approved text is a human-chosen sentence/cue.
The resulting SRT is an estimate, never an alignment to generated audio.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path

UNIT_TO_METHOD = {
    "words_per_minute": "whitespace_tokens",
    "effective_characters_per_minute": "unicode_letters_and_decimal_digits",
}
SUPPORTED_RULES = {
    "unicode_alphanumeric_excluding_spaces_and_punctuation",
    "unicode_letters_and_decimal_digits",
    "unicode_letters_only",
    "non_whitespace_unicode_including_punctuation",
    "whitespace_tokens",
}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def effective_count(text, method="unicode_alphanumeric_excluding_spaces_and_punctuation"):
    if method == "whitespace_tokens":
        return len(text.split())
    if method == "unicode_alphanumeric_excluding_spaces_and_punctuation":
        return sum(ch.isalnum() for ch in text)
    if method == "unicode_letters_and_decimal_digits":
        return sum(ch.isalpha() or ch.isdecimal() for ch in text)
    if method == "unicode_letters_only":
        return sum(ch.isalpha() for ch in text)
    if method == "non_whitespace_unicode_including_punctuation":
        return sum(not ch.isspace() for ch in text)
    raise ValueError("未知有效字符或词数计数规则：" + str(method))


def read_lines(path):
    lines = [line.strip() for line in Path(path).read_text(encoding="utf-8-sig").splitlines()]
    lines = [line for line in lines if line]
    if not lines or any(effective_count(line) == 0 for line in lines):
        raise ValueError("文案须按自然断句逐行填写，每行含有效字符")
    return lines


def duration(path):
    ffprobe = os.environ.get("VIDEO_WORKFLOW_FFPROBE") or "ffprobe"
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    value = float(result.stdout.strip())
    if not math.isfinite(value) or value <= 0:
        raise ValueError("视频/音频时长无效")
    return value


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        f.write(value)


def write_atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            tmp_name = tmp.name
            json.dump(payload, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
        os.replace(tmp_name, path)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            os.unlink(tmp_name)


def timestamp(seconds):
    milliseconds = round(seconds * 1000)
    hours, remainder = divmod(milliseconds, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def get_saved_profile(config_path, locale):
    config_file = Path(config_path).expanduser().resolve()
    config = json.loads(config_file.read_text(encoding="utf-8"))
    profiles = config.get("speech_profiles") or {}
    profile = profiles.get(locale)
    matched_locale = locale
    if profile is None:
        for key, value in profiles.items():
            if key.casefold() == locale.casefold():
                profile = value
                matched_locale = key
                break
    if isinstance(profile, dict) and profile.get("approved") is True:
        return {
            "state": "loaded_saved_profile",
            "locale": matched_locale,
            "profile": profile,
            "notice": f"已自动读取你保存的 {matched_locale} 语速配置，如需调整请随时告知。",
        }
    return {
        "state": "needs_initial_rate",
        "locale": locale,
        "message": f"首次使用 {locale}，请填写参考语速（一次性保存，后续自动沿用）：可直接提供数值、确认该语种估算平均值，或用音频样本测算。",
    }


def save_profile(
    config_path,
    locale,
    rate,
    unit,
    pause,
    tolerance,
    basis,
    *,
    voice_ref="default",
    counting_method=None,
):
    if unit not in UNIT_TO_METHOD:
        raise ValueError("unit 须为 words_per_minute 或 effective_characters_per_minute")
    if not locale or not str(locale).strip():
        raise ValueError("locale 不能为空")
    if not basis or not str(basis).strip():
        raise ValueError("basis 须说明语速来源或估算依据")
    rate_val = float(rate)
    pause_val = float(pause)
    tol_val = float(tolerance)
    if not (math.isfinite(rate_val) and math.isfinite(pause_val) and math.isfinite(tol_val)):
        raise ValueError("语速、停顿或容差必须为有限数字")
    if rate_val <= 0 or pause_val < 0 or tol_val < 0:
        raise ValueError("语速必须大于 0，停顿与容差不能为负")
    method = counting_method or UNIT_TO_METHOD[unit]
    if method not in SUPPORTED_RULES:
        raise ValueError("不支持的计数方法：" + str(method))
    if unit == "words_per_minute" and method != "whitespace_tokens":
        raise ValueError("words_per_minute 必须对应 whitespace_tokens")
    if unit == "effective_characters_per_minute" and method == "whitespace_tokens":
        raise ValueError("effective_characters_per_minute 不能使用 whitespace_tokens")

    config_file = Path(config_path).expanduser().resolve()
    config = json.loads(config_file.read_text(encoding="utf-8"))
    profiles = dict(config.get("speech_profiles") or {})
    profile = {
        "language": locale.strip(),
        "voice_ref": str(voice_ref).strip() or "default",
        "kind": "estimate",
        "value": rate_val,
        "unit": unit,
        "counting_method": method,
        "counting_rule": method,
        "pause_seconds_between_cues": pause_val,
        "max_duration_difference_seconds": tol_val,
        "duration_tolerance_seconds": tol_val,
        "basis": str(basis).strip(),
        "approved": True,
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }
    if unit == "words_per_minute":
        profile["target_wpm"] = rate_val
    else:
        profile["target_effective_cpm"] = rate_val
    profiles[locale.strip()] = profile
    config["speech_profiles"] = profiles
    write_atomic_json(config_file, config)
    return {"state": "saved_profile", "locale": locale.strip(), "profile": profile, "config": str(config_file)}


def calibrate(text_path, audio_path, speech_seconds, locale, output):
    lines = read_lines(text_path)
    full = duration(audio_path)
    span = float(speech_seconds) if speech_seconds is not None else full
    if not math.isfinite(span) or not 0 < span <= full + 0.1:
        raise ValueError("speech-seconds 须为有效讲话时长且不超过音频时长")
    count = effective_count("".join(lines))
    result = {
        "locale": locale,
        "counting_rule": "unicode_alphanumeric_excluding_spaces_and_punctuation",
        "effective_characters": count,
        "sample_audio_seconds": round(full, 3),
        "sample_speech_seconds": round(span, 3),
        "target_effective_cpm": round(count / span * 60, 2),
        "sample_text_sha256": sha(text_path),
        "sample_audio_sha256": sha(audio_path),
        "approved": False,
        "pause_seconds_between_cues": None,
        "max_duration_difference_seconds": None,
        "max_cue_rate_deviation_ratio": None,
        "note": "候选校准值；听审认可后由本语种负责人设 approved=true、停顿、时长容差和逐句语速偏差容差",
    }
    write_new(output, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


def prepare(text_path, clip_path, profile_path, out, *, single_cue=False, start_offset=0.4):
    if isinstance(start_offset, bool) or not isinstance(start_offset, (int, float)) or not math.isfinite(start_offset) or start_offset < 0:
        raise ValueError("start_offset 须为有限非负秒数")
    lines = read_lines(text_path)
    profile = json.loads(Path(profile_path).read_text(encoding="utf-8"))
    if profile.get("approved") is not True:
        raise ValueError("语种参考语速配置尚未经用户确认")
    method = profile.get("counting_rule") or profile.get("counting_method")
    if method not in SUPPORTED_RULES:
        raise ValueError("未知有效字符计数规则")
    raw_rate = profile.get("value", profile.get("target_wpm", profile.get("target_effective_cpm")))
    rate = float(raw_rate)
    pause = float(profile["pause_seconds_between_cues"])
    tolerance = float(profile.get("max_duration_difference_seconds", profile.get("duration_tolerance_seconds")))
    if not all(math.isfinite(x) for x in (rate, pause, tolerance)) or rate <= 0 or pause < 0 or tolerance < 0:
        raise ValueError("语速、停顿或时长容差无效")
    clip_seconds = duration(clip_path)
    counts = [effective_count(line, method=method) for line in lines]
    if any(c <= 0 for c in counts):
        raise ValueError("文案每行均须包含可计数的有效内容")
    rate_key = "target_wpm" if method == "whitespace_tokens" else "target_effective_cpm"
    count_key = "word_count" if method == "whitespace_tokens" else "effective_characters"
    locale = profile.get("locale") or profile.get("language")

    if single_cue:
        merged_text = " ".join(lines)
        total_count = effective_count(merged_text, method=method)
        if total_count <= 0:
            raise ValueError("合并后文案须包含可计数的有效内容")
        expected_speech = total_count / rate * 60
        start_ms = round(start_offset * 1000)
        end_ms = round((start_offset + expected_speech) * 1000)
        clip_ms = math.floor(clip_seconds * 1000)
        expected_total = end_ms / 1000
        difference = round(expected_total - clip_seconds, 3)
        within_clip = start_ms < end_ms <= clip_ms
        status = (
            "ready_for_review"
            if within_clip and abs(difference) <= tolerance
            else "needs_better_clip_or_text_review"
        )
        result = {
            "status": status,
            "purpose": "estimated_pre_heygen_timeline_not_final_audio_alignment",
            "cue_mode": "single_cue",
            "locale": locale,
            "counting_method": method,
            count_key: total_count,
            rate_key: rate,
            "start_offset_seconds": round(start_ms / 1000, 3),
            "estimated_speech_seconds": round(expected_speech, 3),
            "estimated_total_seconds": round(expected_total, 3),
            "pause_seconds_used": 0.0,
            "clip_seconds": round(clip_seconds, 3),
            "difference_seconds": difference,
            "tolerance_seconds": tolerance,
            "fits_within_clip": within_clip,
            "cue_count": 1,
            "text_sha256": sha(text_path),
            "clip_sha256": sha(clip_path),
            "profile_sha256": sha(profile_path),
        }
        out = Path(out)
        out.mkdir(parents=True, exist_ok=False)
        if status == "ready_for_review":
            srt_name = "single-cue.srt"
            srt_path = out / srt_name
            srt_content = f"1\n{timestamp(start_ms / 1000)} --> {timestamp(end_ms / 1000)}\n{merged_text}\n"
            write_new(srt_path, srt_content)
            srt_hash = sha(srt_path)
            result["single_cue_srt"] = srt_name
            result["single_cue_srt_sha256"] = srt_hash
            unit = profile.get("unit") or (
                "words_per_minute" if method == "whitespace_tokens" else "effective_characters_per_minute"
            )
            voice_ref = str(profile.get("voice_ref") or "default").strip() or "default"
            timing_binding = {
                "cue_mode": "single_cue",
                "language": locale,
                "voice_ref": voice_ref,
                "basis": "approved_language_voice_rate",
                "srt_path": srt_name,
                "srt_sha256": srt_hash,
                "merged_text_sha256": hashlib.sha256(merged_text.encode("utf-8")).hexdigest(),
                "start_offset_seconds": result["start_offset_seconds"],
                "pause_seconds": 0.0,
                "rate_profile": {
                    "language": locale,
                    "voice_ref": voice_ref,
                    "kind": "estimate",
                    "value": rate,
                    "unit": unit,
                    "counting_method": method,
                    "duration_tolerance_seconds": tolerance,
                },
                "note": "单段语速绑定模板（pause_seconds=0.0，不改写用户原保存语速配置中的 pause_seconds_between_cues）；送入 speech-gate --timing 前需包装为顶层 {\"language\": ..., \"items\": [...]} 并补齐 item_id、text_sha256 与来自真实授权的 approval_evidence。",
            }
            write_new(out / "single-cue-timing-binding.json", json.dumps(timing_binding, ensure_ascii=False, indent=2) + "\n")
            result["timing_binding"] = "single-cue-timing-binding.json"
        write_new(out / "preflight.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        return result

    expected_speech = sum(counts) / rate * 60
    expected_total = expected_speech + pause * (len(lines) - 1)
    difference = round(expected_total - clip_seconds, 3)
    result = {
        "status": "ready_for_review" if abs(difference) <= tolerance else "needs_better_clip_or_text_review",
        "purpose": "estimated_pre_heygen_timeline_not_final_audio_alignment",
        "locale": locale,
        "counting_method": method,
        count_key: sum(counts),
        rate_key: rate,
        "estimated_speech_seconds": round(expected_speech, 3),
        "estimated_total_seconds": round(expected_total, 3),
        "clip_seconds": round(clip_seconds, 3),
        "difference_seconds": difference,
        "tolerance_seconds": tolerance,
        "cue_count": len(lines),
        "text_sha256": sha(text_path),
        "clip_sha256": sha(clip_path),
        "profile_sha256": sha(profile_path),
    }
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    write_new(out / "preflight.json", json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    if result["status"] != "ready_for_review":
        return result
    cursor = 0.0
    cues = []
    for i, (line, count) in enumerate(zip(lines, counts), 1):
        end = cursor + count / rate * 60
        cues.append(f"{i}\n{timestamp(cursor)} --> {timestamp(end)}\n{line}\n")
        cursor = end + pause
    write_new(out / "planned-not-final.srt", "\n".join(cues) + "\n")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("--text", required=True)
    c.add_argument("--audio", required=True)
    c.add_argument("--speech-seconds", type=float)
    c.add_argument("--locale", required=True)
    c.add_argument("--out", required=True)

    c = sub.add_parser("prepare")
    c.add_argument("--text", required=True)
    c.add_argument("--clip", required=True)
    c.add_argument("--profile", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--single-cue", action="store_true", help="按一次性语速合并为单段（整段）SRT 供随视频同创 HeyGen 草稿")
    c.add_argument("--start-offset", type=float, default=0.4, help="单段模式起播偏移秒数（默认 0.4）")

    c = sub.add_parser("get-profile", help="读取包外项目配置中已保存的语种语速；首次缺失时提示填写一次")
    c.add_argument("--config", required=True)
    c.add_argument("--locale", required=True)

    c = sub.add_parser("save-profile", help="一次性保存语种参考语速到包外项目配置，供后续批次自动沿用")
    c.add_argument("--config", required=True)
    c.add_argument("--locale", required=True)
    c.add_argument("--rate", type=float, required=True)
    c.add_argument("--unit", choices=("words_per_minute", "effective_characters_per_minute"), required=True)
    c.add_argument("--pause", type=float, default=1.0)
    c.add_argument("--tolerance", type=float, default=0.5)
    c.add_argument("--basis", required=True)
    c.add_argument("--voice-ref", default="default")
    c.add_argument("--counting-method")

    a = p.parse_args()
    try:
        if a.action == "calibrate":
            result = calibrate(a.text, a.audio, a.speech_seconds, a.locale, a.out)
        elif a.action == "prepare":
            result = prepare(
                a.text,
                a.clip,
                a.profile,
                a.out,
                single_cue=a.single_cue,
                start_offset=a.start_offset,
            )
        elif a.action == "get-profile":
            result = get_saved_profile(a.config, a.locale)
        else:
            result = save_profile(
                a.config,
                a.locale,
                a.rate,
                a.unit,
                a.pause,
                a.tolerance,
                a.basis,
                voice_ref=a.voice_ref,
                counting_method=a.counting_method,
            )
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        p.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if a.action == "prepare":
        return 0 if result.get("status") == "ready_for_review" else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
