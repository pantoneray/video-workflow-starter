#!/usr/bin/env python3
"""Offline technical QC for an existing video; adapted from project edit.py checks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from ffmpeg_hw import has_videotoolbox_decoder

FREEZE_START = re.compile(r"freeze_start:\s*([0-9.]+)")
FREEZE_END = re.compile(r"freeze_end:\s*([0-9.]+)")
BLACK = re.compile(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)")
MAX_QC_WORKERS = 8


def ffmpeg_bin():
    explicit = os.environ.get("VIDEO_WORKFLOW_FFMPEG")
    if explicit:
        return explicit
    return shutil.which("ffmpeg") or "ffmpeg"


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


def run(args, timeout=120):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def sha256(path):
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_hd_defects(stderr_text, duration_s=0.0):
    starts = [float(x) for x in FREEZE_START.findall(stderr_text)]
    ends = [float(x) for x in FREEZE_END.findall(stderr_text)]
    freeze_pairs = list(zip(starts, ends))
    if len(starts) > len(ends):
        tail_end = max(starts[-1], float(duration_s or 0.0))
        freeze_pairs.append((starts[-1], tail_end))
    freezes = [
        {"start": round(a, 3), "end": round(b, 3), "duration": round(max(0.0, b - a), 3)}
        for a, b in freeze_pairs
    ]
    blacks = [
        {"start": round(float(a), 3), "end": round(float(b), 3), "duration": round(max(0.0, float(b) - float(a)), 3)}
        for a, b in BLACK.findall(stderr_text)
    ]
    return freezes, blacks


def build_qc_decode_cmd(
    path,
    *,
    hd_defects=False,
    use_hwaccel=False,
    freeze_noise_db=-60,
    freeze_min_seconds=0.7,
    black_min_seconds=0.3,
    black_pix_th=0.10,
    ffmpeg=None,
):
    binary = ffmpeg or ffmpeg_bin()
    if not hd_defects:
        cmd = [binary, "-v", "error"]
        if use_hwaccel:
            cmd += ["-hwaccel", "videotoolbox"]
        cmd += ["-i", str(path), "-f", "null", "-"]
        return cmd
    cmd = [binary, "-hide_banner", "-nostdin"]
    if use_hwaccel:
        cmd += ["-hwaccel", "videotoolbox"]
    vf = (
        f"freezedetect=n={freeze_noise_db}dB:d={freeze_min_seconds},"
        f"blackdetect=d={black_min_seconds}:pix_th={black_pix_th}"
    )
    cmd += ["-i", str(path), "-vf", vf, "-f", "null", "-"]
    return cmd


def _resolve_qc_hwaccel(hwaccel, ffmpeg=None):
    mode = hwaccel or "none"
    if mode == "none":
        return False
    if mode == "auto":
        return has_videotoolbox_decoder(ffmpeg or ffmpeg_bin())
    if mode == "videotoolbox":
        if not has_videotoolbox_decoder(ffmpeg or ffmpeg_bin()):
            raise RuntimeError("当前环境不支持 videotoolbox 硬件解码；请改用 --hwaccel auto 或 --hwaccel none")
        return True
    raise ValueError(f"无效的 hwaccel 选项：{mode}")


def inspect(
    path,
    *,
    hd_defects=False,
    hwaccel="none",
    freeze_noise_db=-60,
    freeze_min_seconds=0.7,
    black_min_seconds=0.3,
    black_pix_th=0.10,
):
    path = Path(path)
    probe = run(
        [
            ffprobe_bin(),
            "-v",
            "error",
            "-show_entries",
            "format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames,sample_rate",
            "-of",
            "json",
            str(path),
        ],
        30,
    )
    if probe.returncode:
        raise RuntimeError(probe.stderr.strip() or "ffprobe failed")
    metadata = json.loads(probe.stdout)
    duration_s = float(metadata["format"].get("duration") or 0)
    use_hwaccel = _resolve_qc_hwaccel(hwaccel)
    used_hwaccel = "videotoolbox" if use_hwaccel else "none"
    cmd = build_qc_decode_cmd(
        path,
        hd_defects=hd_defects,
        use_hwaccel=use_hwaccel,
        freeze_noise_db=freeze_noise_db,
        freeze_min_seconds=freeze_min_seconds,
        black_min_seconds=black_min_seconds,
        black_pix_th=black_pix_th,
    )
    decode = run(cmd, 3600)
    if decode.returncode != 0 and use_hwaccel and hwaccel == "auto":
        fallback_cmd = build_qc_decode_cmd(
            path,
            hd_defects=hd_defects,
            use_hwaccel=False,
            freeze_noise_db=freeze_noise_db,
            freeze_min_seconds=freeze_min_seconds,
            black_min_seconds=black_min_seconds,
            black_pix_th=black_pix_th,
        )
        decode = run(fallback_cmd, 3600)
        used_hwaccel = "cpu_fallback" if decode.returncode == 0 else "none"
    video = next((s for s in metadata["streams"] if s["codec_type"] == "video"), None)
    audio = next((s for s in metadata["streams"] if s["codec_type"] == "audio"), None)
    result = {
        "file": str(path.resolve()),
        "sha256": sha256(path),
        "duration_s": duration_s,
        "video": video,
        "audio": audio,
        "decode": "PASS" if decode.returncode == 0 else "FAIL",
        "decode_error": decode.stderr[-500:] if decode.returncode else "",
    }
    if hd_defects:
        freezes, blacks = parse_hd_defects(decode.stderr, duration_s)
        hd_ok = decode.returncode == 0 and not freezes and not blacks
        result["hd_defects"] = {
            "checked": True,
            "hwaccel": used_hwaccel,
            "freezes": freezes,
            "blacks": blacks,
            "freeze_count": len(freezes),
            "black_count": len(blacks),
            "status": "PASS" if hd_ok else "FAIL",
        }
    return result


def qc_failure_reasons(result, require_hd_defects=False):
    reasons = []
    if result.get("decode") != "PASS":
        reasons.append("decode_failed")
    if not result.get("video"):
        reasons.append("missing_video_stream")
    if require_hd_defects:
        defects = result.get("hd_defects") or {}
        if not defects.get("checked"):
            reasons.append("hd_defects_not_checked")
        else:
            if defects.get("freeze_count", 0) > 0:
                reasons.append(f"freeze_detected({defects['freeze_count']})")
            if defects.get("black_count", 0) > 0:
                reasons.append(f"black_detected({defects['black_count']})")
            if defects.get("status") != "PASS" and not any(
                r.startswith(("freeze_detected", "black_detected", "decode_failed")) for r in reasons
            ):
                reasons.append("hd_defects_failed")
    return reasons


def qc_passed(result, require_hd_defects=False):
    return len(qc_failure_reasons(result, require_hd_defects=require_hd_defects)) == 0


def inspect_batch(
    paths,
    *,
    workers=1,
    hd_defects=False,
    hwaccel="none",
    freeze_noise_db=-60,
    freeze_min_seconds=0.7,
    black_min_seconds=0.3,
    black_pix_th=0.10,
    inspector=None,
):
    workers = int(workers)
    if not 1 <= workers <= MAX_QC_WORKERS:
        raise ValueError(f"--workers 须在 1–{MAX_QC_WORKERS} 之间")
    fn = inspector or inspect

    def check_one(item):
        p = Path(item)
        try:
            res = fn(
                p,
                hd_defects=hd_defects,
                hwaccel=hwaccel,
                freeze_noise_db=freeze_noise_db,
                freeze_min_seconds=freeze_min_seconds,
                black_min_seconds=black_min_seconds,
                black_pix_th=black_pix_th,
            )
            reasons = qc_failure_reasons(res, require_hd_defects=hd_defects)
            return res, reasons
        except Exception as exc:
            err_res = {
                "file": str(p.resolve()) if p.exists() else str(p),
                "sha256": "",
                "duration_s": 0.0,
                "video": None,
                "audio": None,
                "decode": "FAIL",
                "decode_error": str(exc),
            }
            if hd_defects:
                err_res["hd_defects"] = {
                    "checked": False,
                    "hwaccel": hwaccel,
                    "freezes": [],
                    "blacks": [],
                    "freeze_count": 0,
                    "black_count": 0,
                    "status": "FAIL",
                }
            return err_res, [f"error:{exc}"]

    path_list = list(paths)
    if workers == 1 or len(path_list) <= 1:
        outcomes = [check_one(p) for p in path_list]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(check_one, path_list))

    results = []
    failures = []
    for res, reasons in outcomes:
        results.append(res)
        if reasons:
            failures.append({"file": res["file"], "reasons": reasons})
    passed = len(results) - len(failures)
    return {
        "status": "PASS" if not failures else "FAIL",
        "total": len(results),
        "passed": passed,
        "failed": len(failures),
        "workers": workers,
        "hd_defects": bool(hd_defects),
        "results": results,
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description="检查视频可解码、时长、流信息、SHA256 及可选高清冻结/黑帧缺陷")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", type=Path, help="单个视频路径（向后兼容默认入口）")
    group.add_argument("--inputs", nargs="+", type=Path, help="多个视频路径（支持 --workers 并发质检）")
    group.add_argument("--manifest", type=Path, help="slice.py 生成的 manifest.json（批量并发质检全部切片）")
    parser.add_argument("--out", type=Path, help="可选 JSON 报告；已有文件拒绝覆盖")
    parser.add_argument("--hd-defects", action="store_true", help="单遍解码同时执行高清 freezedetect + blackdetect")
    parser.add_argument("--hwaccel", choices=["none", "auto", "videotoolbox"], default="none",
                        help="可选解码硬件加速（默认 none；auto 自动探测 videotoolbox 并安全回落 CPU）")
    parser.add_argument("--workers", type=int, default=1, help=f"批量质检并发线程数（1–{MAX_QC_WORKERS}，默认 1）")
    parser.add_argument("--freeze-noise-db", type=float, default=-60)
    parser.add_argument("--freeze-min-seconds", type=float, default=0.7)
    parser.add_argument("--black-min-seconds", type=float, default=0.3)
    parser.add_argument("--black-pix-th", type=float, default=0.10)
    args = parser.parse_args()

    if args.out and args.out.exists():
        parser.error("报告已存在；请使用新路径")
    if not 1 <= args.workers <= MAX_QC_WORKERS:
        parser.error(f"--workers 须在 1–{MAX_QC_WORKERS} 之间")

    if args.input is not None:
        if not args.input.is_file():
            parser.error("输入文件不存在")
        result = inspect(
            args.input,
            hd_defects=args.hd_defects,
            hwaccel=args.hwaccel,
            freeze_noise_db=args.freeze_noise_db,
            freeze_min_seconds=args.freeze_min_seconds,
            black_min_seconds=args.black_min_seconds,
            black_pix_th=args.black_pix_th,
        )
        ok = qc_passed(result, require_hd_defects=args.hd_defects)
    else:
        if args.manifest is not None:
            if not args.manifest.is_file():
                parser.error("manifest 文件不存在")
            data = json.loads(args.manifest.read_text(encoding="utf-8"))
            targets = [Path(seg["file"]) for seg in data.get("segments", [])]
            if not targets:
                parser.error("manifest 中没有切片记录")
        else:
            targets = list(args.inputs)
        result = inspect_batch(
            targets,
            workers=args.workers,
            hd_defects=args.hd_defects,
            hwaccel=args.hwaccel,
            freeze_noise_db=args.freeze_noise_db,
            freeze_min_seconds=args.freeze_min_seconds,
            black_min_seconds=args.black_min_seconds,
            black_pix_th=args.black_pix_th,
        )
        ok = result["status"] == "PASS"

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
