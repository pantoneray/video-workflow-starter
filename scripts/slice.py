#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""slice.py — 源片 + cuts.json → 片段目录 + manifest.json

用法：
  python3 scripts/slice.py --input <源片.mp4> --cuts <cuts.json> --out <目录> [--dry-run]
  python3 scripts/slice.py --input <源片.mp4> --cuts <cuts.json> --out <目录> \
      --encoder auto|libx264|videotoolbox [--vt-quality 70] [--workers N] [--with-qc]

cuts.json 结构：
  [{"start": 0.0, "end": 4.872, "label": "sample"}]

manifest.json 每段含：index / label / note / start / end / file / duration / resolution / sha256。
默认切片用重编码（libx264 + AAC），可选 VideoToolbox 硬件编码，保证入出点精确。
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

from check_output import (
    MAX_QC_WORKERS,
    inspect as qc_inspect,
    qc_failure_reasons,
    qc_passed,
)
from ffmpeg_hw import (
    ffmpeg_bin,
    ffprobe_bin,
    plan_slice_execution,
    resolve_slice_encoder,
)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_video(path):
    r = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,width,height", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30,
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe 失败：{r.stderr[:200]}")
    data = json.loads(r.stdout)
    s = next(x for x in data["streams"] if x["codec_type"] == "video")
    return float(data["format"]["duration"]), int(s["width"]), int(s["height"])


def safe_name(label):
    return "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in str(label)).strip("-") or "seg"


def build_slice_cmd(source, segment, *, encoder="libx264", vt_quality=70, threads=None, ffmpeg=None):
    binary = ffmpeg or ffmpeg_bin()
    if encoder == "videotoolbox":
        return [
            binary, "-n",
            "-hwaccel", "videotoolbox",
            "-ss", str(segment["start"]), "-to", str(segment["end"]),
            "-i", str(source),
            "-c:v", "h264_videotoolbox", "-q:v", str(int(vt_quality)), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            segment["file"],
        ]
    if encoder == "libx264":
        cmd = [
            binary, "-n",
            "-ss", str(segment["start"]), "-to", str(segment["end"]),
            "-i", str(source),
            "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
        ]
        if threads is not None:
            cmd += ["-threads", str(int(threads))]
        cmd += [
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            segment["file"],
        ]
        return cmd
    raise ValueError(f"不支持的编码器：{encoder}")


def _default_slice_one(source, segment, encoder, vt_quality, threads):
    cmd = build_slice_cmd(source, segment, encoder=encoder, vt_quality=vt_quality, threads=threads)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise RuntimeError(f"切片 {segment['label']} 失败：{r.stderr[-300:]}")
    dur, w, h = probe_video(segment["file"])
    return round(dur, 3), f"{w}x{h}"


def execute_slice_manifest(
    source,
    manifest,
    *,
    encoder="libx264",
    vt_quality=70,
    workers=None,
    with_qc=False,
    qc_workers=2,
    qc_hd_defects=True,
    qc_hwaccel="none",
    cpu_count=None,
    slice_runner=None,
    qc_runner=None,
    hasher=sha256,
):
    vt_quality = int(vt_quality)
    if not 1 <= vt_quality <= 100:
        raise ValueError("--vt-quality 须在 1–100 之间")
    qc_workers = int(qc_workers)
    if not 1 <= qc_workers <= MAX_QC_WORKERS:
        raise ValueError(f"--qc-workers 须在 1–{MAX_QC_WORKERS} 之间")

    effective_encoder = resolve_slice_encoder(encoder)
    effective_workers, libx264_threads = plan_slice_execution(
        effective_encoder, workers, cpu_count=cpu_count
    )
    do_slice = slice_runner or _default_slice_one
    do_qc = qc_runner or qc_inspect

    manifest["encoder"] = effective_encoder
    manifest["workers"] = effective_workers
    if libx264_threads is not None:
        manifest["libx264_threads"] = libx264_threads

    segments = manifest["segments"]

    # Fast, exact original serial path when no concurrency and no inline QC.
    if not with_qc and effective_workers == 1:
        for s in segments:
            dur, res = do_slice(source, s, effective_encoder, vt_quality, libx264_threads)
            s["duration"] = dur
            s["resolution"] = res
            s["sha256"] = hasher(s["file"])
        return manifest, True

    # Concurrent slicing without inline QC.
    if not with_qc:
        def encode_only(s):
            dur, res = do_slice(source, s, effective_encoder, vt_quality, libx264_threads)
            digest = hasher(s["file"])
            return dur, res, digest

        with ThreadPoolExecutor(max_workers=effective_workers) as pool:
            futures = [(s, pool.submit(encode_only, s)) for s in segments]
            errors = []
            for s, fut in futures:
                try:
                    dur, res, digest = fut.result()
                    s["duration"] = dur
                    s["resolution"] = res
                    s["sha256"] = digest
                except Exception as exc:
                    errors.append(f"#{s['index']}({s['label']}): {exc}")
        if errors:
            raise RuntimeError("切片失败：" + "；".join(errors))
        return manifest, True

    # Producer-consumer pipeline: encode in slice_pool, immediately hand off each finished
    # clip to background CPU qc_pool without waiting for remaining slices to finish.
    qc_futures = {}
    slice_errors = {}

    def run_qc_for_segment(s):
        return do_qc(
            Path(s["file"]),
            hd_defects=qc_hd_defects,
            hwaccel=qc_hwaccel,
        )

    with ThreadPoolExecutor(max_workers=qc_workers) as qc_pool:
        def produce_and_dispatch(s):
            dur, res = do_slice(source, s, effective_encoder, vt_quality, libx264_threads)
            s["duration"] = dur
            s["resolution"] = res
            qc_fut = qc_pool.submit(run_qc_for_segment, s)
            return qc_fut

        with ThreadPoolExecutor(max_workers=effective_workers) as slice_pool:
            slice_futures = [(s, slice_pool.submit(produce_and_dispatch, s)) for s in segments]
            for s, sfut in slice_futures:
                try:
                    qc_futures[s["index"]] = sfut.result()
                except Exception as exc:
                    slice_errors[s["index"]] = str(exc)

        failures = []
        for s in segments:
            idx = s["index"]
            if idx in slice_errors:
                s["qc"] = {
                    "status": "FAIL",
                    "decode": "FAIL",
                    "decode_error": slice_errors[idx],
                    "reasons": [f"slice_failed:{slice_errors[idx]}"],
                }
                failures.append({
                    "index": idx,
                    "label": s["label"],
                    "file": s["file"],
                    "reasons": s["qc"]["reasons"],
                })
                continue

            try:
                qc_res = qc_futures[idx].result()
                reasons = qc_failure_reasons(qc_res, require_hd_defects=qc_hd_defects)
                passed = len(reasons) == 0
                qc_res = dict(qc_res)
                qc_res["status"] = "PASS" if passed else "FAIL"
                if reasons:
                    qc_res["reasons"] = reasons
                s["qc"] = qc_res
                s["sha256"] = qc_res.get("sha256") or hasher(s["file"])
                if not passed:
                    failures.append({
                        "index": idx,
                        "label": s["label"],
                        "file": s["file"],
                        "reasons": reasons,
                    })
            except Exception as exc:
                if Path(s["file"]).is_file():
                    s["sha256"] = hasher(s["file"])
                s["qc"] = {
                    "status": "FAIL",
                    "decode": "FAIL",
                    "decode_error": str(exc),
                    "reasons": [f"qc_error:{exc}"],
                }
                failures.append({
                    "index": idx,
                    "label": s["label"],
                    "file": s["file"],
                    "reasons": s["qc"]["reasons"],
                })

    passed_count = len(segments) - len(failures)
    manifest["qc_summary"] = {
        "enabled": True,
        "hd_defects": bool(qc_hd_defects),
        "qc_workers": qc_workers,
        "qc_hwaccel": qc_hwaccel,
        "status": "PASS" if not failures else "FAIL",
        "total": len(segments),
        "passed": passed_count,
        "failed": len(failures),
        "failures": failures,
    }
    return manifest, (len(failures) == 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", help="可选：本机 JSON 配置")
    ap.add_argument("--input")
    ap.add_argument("--cuts", required=True)
    ap.add_argument("--out")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--encoder", choices=["auto", "libx264", "videotoolbox"], default="libx264",
                    help="视频编码器：libx264（默认兼容）、videotoolbox（macOS 硬件）、auto（自动探测并回落）")
    ap.add_argument("--vt-quality", type=int, default=70,
                    help="VideoToolbox 质量参数 -q:v（1–100，默认 70，4K 实测 SSIM >= 0.98）")
    ap.add_argument("--workers", type=int, default=None,
                    help="切片并发数（libx264 默认 1 并自动限流 -threads；videotoolbox 默认 2，上限 4）")
    ap.add_argument("--with-qc", action="store_true",
                    help="启用切片-质检生产者-消费者流水线（每完成一条立即在后台做完整解码+高清冻结/黑帧质检）")
    ap.add_argument("--qc-workers", type=int, default=2,
                    help=f"流水线后台质检线程数（1–{MAX_QC_WORKERS}，默认 2）")
    ap.add_argument("--qc-hwaccel", choices=["none", "auto", "videotoolbox"], default="none",
                    help="流水线质检解码加速（默认 none，利用空闲 CPU 核避免与硬件编码争抢）")
    a = ap.parse_args()

    config = json.loads(Path(a.config).read_text(encoding="utf-8")) if a.config else {}
    a.input = a.input or config.get("paths", {}).get("input")
    a.out = a.out or config.get("paths", {}).get("output")
    if not a.input or not a.out:
        ap.error("请用 --input/--out 或配置文件 paths.input/paths.output 指定路径")
    source = Path(a.input).expanduser().resolve()
    if not source.is_file():
        ap.error("输入视频不存在")
    source_duration, _, _ = probe_video(source)
    cuts = json.loads(Path(a.cuts).read_text(encoding="utf-8"))
    if not isinstance(cuts, list) or not cuts:
        raise SystemExit("cuts.json 要是一个非空数组")
    for i, cut in enumerate(cuts, 1):
        try:
            start, end = float(cut["start"]), float(cut["end"])
        except (KeyError, TypeError, ValueError):
            raise SystemExit(f"第 {i} 段缺少有效 start/end")
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= source_duration + 0.05):
            raise SystemExit(f"第 {i} 段超出源片时长或时间无效")

    out = Path(a.out)
    segdir = out / "segments"
    if out.resolve() == source or source in out.resolve().parents:
        raise SystemExit("输出目录不能是源视频或其上级目录")

    manifest = {
        "source": str(source),
        "cuts_file": str(Path(a.cuts).resolve()),
        "segments": [],
    }
    for i, c in enumerate(cuts, 1):
        seg = segdir / f"seg-{i:02d}-{safe_name(c.get('label'))}.mp4"
        manifest["segments"].append({
            "index": i,
            "label": c.get("label", f"seg-{i}"),
            "note": c.get("note", ""),
            "start": float(c["start"]),
            "end": float(c["end"]),
            "file": str(seg),
        })

    if a.dry_run:
        try:
            effective_encoder = resolve_slice_encoder(a.encoder)
            effective_workers, libx264_threads = plan_slice_execution(effective_encoder, a.workers)
        except (ValueError, RuntimeError) as exc:
            sys.stderr.write(str(exc) + "\n")
            raise SystemExit(2)
        manifest["encoder"] = effective_encoder
        manifest["workers"] = effective_workers
        if libx264_threads is not None:
            manifest["libx264_threads"] = libx264_threads
        if a.with_qc:
            manifest["qc_summary"] = {"enabled": True, "hd_defects": True, "qc_workers": a.qc_workers, "status": "DRY_RUN"}
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return

    if (out / "manifest.json").exists() or any(Path(s["file"]).exists() for s in manifest["segments"]):
        raise SystemExit("输出已存在；请使用新的运行目录，避免覆盖历史")
    segdir.mkdir(parents=True, exist_ok=True)

    try:
        manifest, ok = execute_slice_manifest(
            source,
            manifest,
            encoder=a.encoder,
            vt_quality=a.vt_quality,
            workers=a.workers,
            with_qc=a.with_qc,
            qc_workers=a.qc_workers,
            qc_hd_defects=True,
            qc_hwaccel=a.qc_hwaccel,
        )
    except (ValueError, RuntimeError) as exc:
        sys.stderr.write(str(exc) + "\n")
        raise SystemExit(2)

    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    if not ok:
        failed_items = manifest.get("qc_summary", {}).get("failures", [])
        sys.stderr.write(f"切片或质检存在 {len(failed_items)} 条失败；详见 {out / 'manifest.json'}\n")
        raise SystemExit(2)


if __name__ == "__main__":
    main()
