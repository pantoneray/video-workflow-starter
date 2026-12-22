#!/usr/bin/env python3
"""Resume bounded scans of long videos and report actual covered intervals."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from select_candidates import MAX_PREVIEW_WORKERS, merge, scan
from slice import probe_video

MAX_SEGMENT_WORKERS = 4


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def intervals(start, end, segment_seconds, minimum, overlap=0):
    spans = []
    cursor = start
    while cursor < end - 0.001:
        stop = min(cursor + segment_seconds + overlap, end)
        if end - stop < minimum and stop < end:
            stop = end
        spans.append((round(cursor, 3), round(stop - cursor, 3)))
        if stop == end:
            break
        cursor += segment_seconds
    return spans


def run(source, rules, out, scan_start=0, scan_seconds=None, segment_seconds=600,
        max_candidates=0, scanner=scan, prober=probe_video,
        workers=1, scan_mode="native", fast_scan=False, preview_workers=1):
    source, rules, out = Path(source).expanduser().resolve(), Path(rules).resolve(), Path(out)
    if not source.is_file() or not rules.is_file():
        raise FileNotFoundError("源视频或规则不存在")
    workers = int(workers)
    preview_workers = int(preview_workers)
    effective_mode = "fast" if fast_scan else (scan_mode or "native")
    if not 1 <= workers <= MAX_SEGMENT_WORKERS:
        raise ValueError(f"workers 须在 1–{MAX_SEGMENT_WORKERS} 之间")
    if not 1 <= preview_workers <= MAX_PREVIEW_WORKERS:
        raise ValueError(f"preview_workers 须在 1–{MAX_PREVIEW_WORKERS} 之间")
    if effective_mode not in ("native", "fast"):
        raise ValueError(f"无效的扫描模式：{effective_mode}")
    duration = prober(source)[0]
    start = float(scan_start)
    end = min(duration, start + float(scan_seconds)) if scan_seconds is not None else duration
    if start < 0 or start >= duration or end - start < 30 or segment_seconds < 30 or max_candidates < 0:
        raise ValueError("扫描范围或分段参数无效")
    out.mkdir(parents=True, exist_ok=True)
    source_info = {"path": str(source), "size": source.stat().st_size,
                   "mtime_ns": source.stat().st_mtime_ns, "rules_sha256": file_hash(rules)}
    overlap = float(json.loads(rules.read_text(encoding="utf-8")).get("max_seconds", 45))
    scan_parameters = {
        "algorithm_version": 2,
        "overlap_seconds": overlap,
        "segment_seconds": float(segment_seconds),
        "max_candidates": int(max_candidates),
    }
    if effective_mode != "native":
        scan_parameters["scan_mode"] = effective_mode
    manifest_path = out / "scan-manifest.json"
    if manifest_path.exists():
        previous = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (previous.get("source_info") != source_info or previous.get("requested_range") != [start, end]
                or previous.get("scan_parameters") != scan_parameters):
            raise ValueError("源片、规则或扫描范围已变化；须使用新输出目录")
    else:
        manifest_path.write_text(json.dumps({"source_info": source_info, "requested_range": [start, end],
                                            "scan_parameters": scan_parameters}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    spans = list(enumerate(intervals(start, end, segment_seconds, 30, overlap), 1))
    segment_results = {}
    pending = []
    resumed = 0
    for index, (segment_start, length) in spans:
        segment_dir = out / f"segment-{index:04d}"
        result_path = segment_dir / "candidates.json"
        if result_path.is_file():
            result = json.loads(result_path.read_text(encoding="utf-8"))
            if (result.get("source") != str(source) or result.get("scan_start") != segment_start
                    or abs(result.get("scan_seconds", 0) - length) > 0.01):
                raise ValueError("已有分段结果与本次扫描不符；须使用新输出目录")
            segment_results[index] = result
            resumed += 1
        elif segment_dir.exists():
            raise ValueError("分段目录不完整；请人工核查后移动残留目录，再续跑：" + str(segment_dir))
        else:
            pending.append((index, segment_start, length, segment_dir))

    def scan_segment(task):
        index, segment_start, length, segment_dir = task
        seg_args = SimpleNamespace(
            input=str(source),
            rules=str(rules),
            out=str(segment_dir),
            scan_start=segment_start,
            scan_seconds=length,
            max_candidates=max_candidates,
            scan_mode=effective_mode,
            fast_scan=(effective_mode == "fast"),
            workers=preview_workers,
        )
        return index, scanner(seg_args)

    if pending:
        if workers == 1 or len(pending) == 1:
            for task in pending:
                index, result = scan_segment(task)
                segment_results[index] = result
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for index, result in pool.map(scan_segment, pending):
                    segment_results[index] = result

    coverage, all_candidates = [], []
    for index, (segment_start, length) in spans:
        result = segment_results[index]
        coverage.append([segment_start, round(segment_start + length, 3)])
        ordered_candidates = sorted(
            result.get("candidates", []),
            key=lambda c: (float(c["start"]), float(c["end"]), int(c.get("id", 0))),
        )
        for candidate in ordered_candidates:
            candidate = dict(candidate)
            candidate["segment"] = index
            if not any(abs(candidate["start"] - old["start"]) < 1 and abs(candidate["end"] - old["end"]) < 1
                       for old in all_candidates):
                all_candidates.append(candidate)
    for number, candidate in enumerate(all_candidates, 1):
        candidate["segment_candidate_id"] = candidate["id"]
        candidate["id"] = number
    covered = merge(coverage)
    report = {"source": str(source), "rules": str(rules), "action_review_required": True, "source_info": source_info, "scan_parameters": scan_parameters,
              "source_duration": duration, "requested_range": [start, end],
              "covered_intervals": coverage, "coverage_seconds": round(sum(b-a for a, b in covered), 3),
              "full_source_covered": len(covered) == 1 and covered[0][0] == 0 and abs(covered[0][1] - duration) < 0.01,
              "segments_resumed": resumed, "candidates": all_candidates,
              "note": "覆盖只表示机械扫描过该时段；候选仍需 Agent 视觉检查，未证明整片均有合格画面"}
    (out / "coverage.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True)
    p.add_argument("--rules", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--scan-start", type=float, default=0)
    p.add_argument("--scan-seconds", type=float)
    p.add_argument("--segment-seconds", type=float, default=600)
    p.add_argument("--max-candidates", type=int, default=0)
    p.add_argument("--workers", type=int, default=1, help="分段并发扫描线程数（1–4，默认 1）")
    p.add_argument("--scan-mode", choices=["native", "fast"], default="native",
                   help="探测模式：native（默认原两遍）或 fast（单遍降分辨率快速探测）")
    p.add_argument("--fast-scan", action="store_true", help="等同于 --scan-mode fast")
    p.add_argument("--preview-workers", type=int, default=1, help="每段抽帧并发数（1–8，默认 1）")
    args = p.parse_args()
    result = run(args.input, args.rules, args.out, args.scan_start, args.scan_seconds,
                 args.segment_seconds, args.max_candidates,
                 workers=args.workers, scan_mode=args.scan_mode,
                 fast_scan=args.fast_scan, preview_workers=args.preview_workers)
    print(json.dumps({"covered_intervals": result["covered_intervals"],
                      "candidates": len(result["candidates"]), "full_source_covered": result["full_source_covered"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
