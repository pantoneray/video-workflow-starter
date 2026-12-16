#!/usr/bin/env python3
"""Mandatory language/voice timing validation before HeyGen uploads."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile

VERSION = "2.0.0"
RATE_BASES = {"user_supplied_rate", "approved_language_voice_rate"}
COUNTING_METHODS = {
    "whitespace_tokens": "words_per_minute",
    "non_whitespace_unicode_including_punctuation": "effective_characters_per_minute",
    "unicode_letters_only": "effective_characters_per_minute",
    "unicode_letters_and_decimal_digits": "effective_characters_per_minute",
    "unicode_alphanumeric_excluding_spaces_and_punctuation": "effective_characters_per_minute",
}


class TimingError(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise TimingError(code)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def number(value, *, positive=False):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and (value > 0 if positive else value >= 0)
    )


def resolve_relative(raw_path, *roots):
    text = str(raw_path or "").strip()
    if not text:
        return Path("")
    candidate = Path(text)
    if candidate.is_absolute():
        return candidate
    for root in roots:
        if root is not None:
            resolved = Path(root) / candidate
            if resolved.exists():
                return resolved
    return Path(roots[0]) / candidate if roots and roots[0] is not None else candidate


def evidence(ref, *roots):
    require(isinstance(ref, dict), "evidence_file_binding_missing")
    raw_path = str(ref.get("path") or "").strip()
    require(bool(raw_path), "evidence_file_missing")
    path = resolve_relative(raw_path, *roots)
    require(path.is_file(), "evidence_file_missing")
    raw = path.read_bytes()
    require(digest(raw) == ref.get("sha256"), "evidence_file_changed")
    return raw


def units(text, method):
    if method == "whitespace_tokens":
        return len(text.split())
    if method == "non_whitespace_unicode_including_punctuation":
        return sum(not x.isspace() for x in text)
    if method == "unicode_letters_only":
        return sum(x.isalpha() for x in text)
    if method == "unicode_letters_and_decimal_digits":
        return sum(x.isalpha() or x.isdecimal() for x in text)
    if method == "unicode_alphanumeric_excluding_spaces_and_punctuation":
        return sum(x.isalnum() for x in text)
    raise TimingError("unsupported_counting_method")


def has_parenthetical_gloss(text):
    return any(ch in text for ch in ("(", ")", "（", "）"))


def parse_srt(raw):
    blocks = re.split(r"\n\s*\n", raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip())
    windows, text, last = [], [], 0.0

    def seconds(stamp):
        h, m, s, ms = map(int, re.split("[:,]", stamp))
        require(m < 60 and s < 60, "invalid_timecode")
        return h * 3600 + m * 60 + s + ms / 1000

    for index, block in enumerate(blocks, 1):
        lines = block.splitlines()
        require(len(lines) >= 3 and lines[0].strip() == str(index), "invalid_srt_sequence")
        match = re.fullmatch(r"(\d{2,}:\d{2}:\d{2},\d{3}) --> (\d{2,}:\d{2}:\d{2},\d{3})", lines[1].strip())
        require(match is not None, "invalid_timecode")
        start, end = map(seconds, match.groups())
        require(last <= start < end, "overlapping_or_empty_speech_window")
        last = end
        windows.append((start, end))
        text.extend(lines[2:])
    joined = " ".join(" ".join(text).split())
    require(not has_parenthetical_gloss(joined), "parenthetical_gloss_in_spoken_copy")
    return windows, joined


def validate_binding(row, binding, *, language, roots):
    text = row.get("translation", row.get("text", ""))
    require(isinstance(text, str) and bool(text.strip()), "copy_text_missing")
    require(not has_parenthetical_gloss(text), "parenthetical_gloss_in_spoken_copy")
    actual_hash = digest(text.encode("utf-8"))
    require(actual_hash == row.get("translation_sha256"), "copy_hash_changed")
    require(isinstance(binding, dict), "speech_timing_binding_missing")
    require(
        binding.get("item_id") == row["item_id"] and binding.get("text_sha256") == actual_hash,
        "speech_timing_not_bound_to_current_copy",
    )
    require(bool(binding.get("voice_ref")), "voice_binding_missing")
    raw_srt_path = str(binding.get("srt_path") or "").strip()
    require(bool(raw_srt_path), "srt_missing")
    path = resolve_relative(raw_srt_path, *roots)
    require(path.is_file(), "srt_missing")
    raw = path.read_bytes()
    require(digest(raw) == binding.get("srt_sha256"), "speech_timing_srt_changed")
    windows, srt_text = parse_srt(raw)
    require(srt_text == " ".join(text.split()), "srt_copy_mismatch")
    approval = json.loads(evidence(binding.get("approval_evidence"), *roots).decode("utf-8"))
    require(approval.get("approved") is True and bool(approval.get("source_ref")), "timing_approval_missing")
    require(
        approval.get("language") == language and approval.get("voice_ref") == binding["voice_ref"],
        "approval_language_or_voice_mismatch",
    )
    window_seconds = sum(end - start for start, end in windows)
    basis = binding.get("basis")
    metrics = {"basis": basis, "window_seconds": round(window_seconds, 6), "measured_audio_rate": False}
    if basis == "user_approved_same_draft":
        require(bool(binding.get("proofread_id")), "same_draft_id_missing")
        require(
            all(
                approval.get(k) == v
                for k, v in {
                    "item_id": row["item_id"],
                    "text_sha256": actual_hash,
                    "srt_sha256": digest(raw),
                    "proofread_id": binding["proofread_id"],
                }.items()
            ),
            "same_draft_approval_mismatch",
        )
        snapshot = json.loads(evidence(binding.get("snapshot_evidence"), *roots).decode("utf-8"))
        require(
            snapshot.get("read_only") is True
            and snapshot.get("job") == binding["proofread_id"]
            and snapshot.get("current_srt_sha256") == digest(raw)
            and snapshot.get("user_reports_current_speed_normal") is True,
            "same_draft_snapshot_mismatch",
        )
    else:
        require(basis in RATE_BASES, "speech_rate_basis_missing")
        profile = binding.get("rate_profile")
        require(isinstance(profile, dict), "rate_profile_missing")
        require(
            profile.get("language") == language and profile.get("voice_ref") == binding["voice_ref"],
            "profile_language_or_voice_mismatch",
        )
        require(approval.get("rate_profile") == profile, "rate_profile_not_approved")
        require(profile.get("kind") == "estimate", "measured_rate_requires_audio_adapter")
        require(number(profile.get("value"), positive=True), "invalid_speech_rate")
        method = profile.get("counting_method")
        require(method in COUNTING_METHODS, "unsupported_counting_method")
        expected_unit = COUNTING_METHODS[method]
        require(profile.get("unit") == expected_unit, "speech_rate_unit_mismatch")
        count = units(srt_text, method)
        require(count > 0, "empty_speech_text")
        pause = binding.get("pause_seconds")
        require(number(pause), "natural_pause_seconds_missing")
        tolerance = profile.get("duration_tolerance_seconds")
        require(number(tolerance), "duration_tolerance_missing")
        expected = count * 60 / profile["value"] + pause
        require(
            abs(window_seconds - expected) <= tolerance + 0.001 * len(windows),
            "speech_window_does_not_match_language_voice_rate",
        )
        metrics.update(
            count=count,
            counting_method=method,
            expected_seconds=round(expected, 6),
            rate=profile["value"],
            unit=profile["unit"],
            kind=profile["kind"],
        )
    return {"raw": raw, "windows": windows, "metrics": metrics}


def check_gate(copy_path, timing_path, *, language, phase, manifest_path=None, item_ids=None):
    rows = read(copy_path)
    require(isinstance(rows, list) and bool(rows), "copy_list_missing")
    require(len({x["item_id"] for x in rows}) == len(rows), "duplicate_copy_item")
    if item_ids:
        require(set(item_ids) <= {x["item_id"] for x in rows}, "unknown_requested_item")
        rows = [x for x in rows if x["item_id"] in item_ids]
    require(phase in {"prepare", "upload"}, "unknown_gate_phase")
    result = {
        "gate_version": VERSION,
        "at": datetime.now(timezone.utc).isoformat(),
        "language": language,
        "phase": phase,
        "status": "blocked",
        "items": [],
        "inputs": {
            "copy_sha256": digest(Path(copy_path).read_bytes()),
            "gate_sha256": digest(Path(__file__).read_bytes()),
        },
    }
    try:
        timing_file = Path(timing_path)
        data = read(timing_file)
        result["inputs"]["timing_sha256"] = digest(timing_file.read_bytes())
        require(data.get("language") == language, "speech_timing_language_mismatch")
        bindings = {x["item_id"]: x for x in data["items"]}
        require(len(bindings) == len(data["items"]), "duplicate_timing_item")
        roots = (timing_file.parent, timing_file.parent.parent)
        manifest = {}
        if phase == "upload":
            require(manifest_path is not None, "upload_manifest_required")
            mr = read(manifest_path)["items"]
            manifest = {x["item_id"]: x for x in mr}
            require(len(manifest) == len(mr), "duplicate_manifest_item")
            result["inputs"]["manifest_sha256"] = digest(Path(manifest_path).read_bytes())
        for row in rows:
            item = {"item_id": row["item_id"], "status": "blocked"}
            try:
                valid = validate_binding(row, bindings.get(row["item_id"]), language=language, roots=roots)
                if phase == "upload":
                    upload = manifest.get(row["item_id"], {})
                    require(upload.get("translation_sha256") == row["translation_sha256"], "upload_copy_mismatch")
                    require(upload.get("subtitle_sha256") == digest(valid["raw"]), "submitted_srt_not_reviewed_timing")
                    sub_path = resolve_relative(upload.get("subtitle", ""), Path(manifest_path).parent, *roots)
                    require(sub_path.is_file(), "submitted_srt_missing")
                    require(digest(sub_path.read_bytes()) == digest(valid["raw"]), "submitted_srt_changed")
                    require(
                        number(upload.get("duration_s"), positive=True)
                        and valid["windows"][-1][1] <= upload["duration_s"] + 0.001,
                        "speech_timing_exceeds_picture",
                    )
                item.update(
                    status="pass",
                    translation_sha256=row["translation_sha256"],
                    srt_sha256=digest(valid["raw"]),
                    **valid["metrics"],
                )
            except (ValueError, OSError, KeyError, TypeError) as exc:
                item["error"] = str(exc)[:240]
            result["items"].append(item)
        if all(x["status"] == "pass" for x in result["items"]):
            result["status"] = "pass"
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result["error"] = str(exc)[:240]
    return result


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--copy", type=Path, required=True)
    parser.add_argument("--timing", type=Path, required=True)
    parser.add_argument("--language", required=True)
    parser.add_argument("--phase", choices=("prepare", "upload"), required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--item", action="append")
    parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = check_gate(
            args.copy,
            args.timing,
            language=args.language,
            phase=args.phase,
            manifest_path=args.manifest,
            item_ids=args.item,
        )
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result = {"gate_version": VERSION, "status": "blocked", "error": str(exc)[:240]}
    write_receipt(args.receipt, result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
