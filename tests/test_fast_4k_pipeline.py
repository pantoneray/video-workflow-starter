import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import batch_clips
import check_output
import ffmpeg_hw
import scan_long
import select_candidates
import slice as slice_mod


class HardwareAccelAndPolicyTests(unittest.TestCase):
    def tearDown(self):
        ffmpeg_hw.clear_hwaccel_cache()

    def test_non_macos_returns_false_and_auto_falls_back(self):
        ffmpeg_hw.clear_hwaccel_cache()
        with patch.object(ffmpeg_hw, "is_macos", return_value=False):
            self.assertFalse(ffmpeg_hw.has_videotoolbox_decoder())
            self.assertFalse(ffmpeg_hw.has_videotoolbox_encoder())
            self.assertEqual(ffmpeg_hw.resolve_slice_encoder("auto"), "libx264")
            self.assertEqual(ffmpeg_hw.resolve_slice_encoder("libx264"), "libx264")
            with self.assertRaises(RuntimeError):
                ffmpeg_hw.resolve_slice_encoder("videotoolbox")

    def test_auto_selects_videotoolbox_when_supported(self):
        with patch.object(ffmpeg_hw, "has_videotoolbox_encoder", return_value=True):
            self.assertEqual(ffmpeg_hw.resolve_slice_encoder("auto"), "videotoolbox")
            self.assertEqual(ffmpeg_hw.resolve_slice_encoder("videotoolbox"), "videotoolbox")
            self.assertEqual(ffmpeg_hw.resolve_slice_encoder("libx264"), "libx264")

    def test_anti_contention_policy_for_libx264_and_videotoolbox(self):
        # libx264 default is strictly serial (no threads override)
        self.assertEqual(ffmpeg_hw.plan_slice_execution("libx264", None, cpu_count=20), (1, None))
        self.assertEqual(ffmpeg_hw.plan_slice_execution("libx264", 1, cpu_count=20), (1, None))
        # Explicit libx264 concurrency caps workers and sets per-process -threads
        self.assertEqual(ffmpeg_hw.plan_slice_execution("libx264", 2, cpu_count=20), (2, 10))
        self.assertEqual(ffmpeg_hw.plan_slice_execution("libx264", 8, cpu_count=20), (4, 5))
        # On small CPUs (<=7 cores), libx264 stays serial to prevent negative scaling
        self.assertEqual(ffmpeg_hw.plan_slice_execution("libx264", 4, cpu_count=4), (1, None))
        # VideoToolbox defaults to 2 hardware workers and caps at 4
        self.assertEqual(ffmpeg_hw.plan_slice_execution("videotoolbox", None, cpu_count=20), (2, None))
        self.assertEqual(ffmpeg_hw.plan_slice_execution("videotoolbox", 1, cpu_count=20), (1, None))
        self.assertEqual(ffmpeg_hw.plan_slice_execution("videotoolbox", 8, cpu_count=20), (4, None))
        with self.assertRaises(ValueError):
            ffmpeg_hw.plan_slice_execution("libx264", 0, cpu_count=20)

    def test_slice_command_construction_backward_compat_and_vt(self):
        seg = {"start": 10.5, "end": 55.5, "file": "/tmp/out.mp4"}
        default_cmd = slice_mod.build_slice_cmd("/tmp/src.mp4", seg, encoder="libx264", ffmpeg="ffmpeg")
        self.assertEqual(
            default_cmd,
            [
                "ffmpeg", "-n",
                "-ss", "10.5", "-to", "55.5",
                "-i", "/tmp/src.mp4",
                "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "/tmp/out.mp4",
            ],
        )
        throttled_cmd = slice_mod.build_slice_cmd(
            "/tmp/src.mp4", seg, encoder="libx264", threads=5, ffmpeg="ffmpeg"
        )
        self.assertIn("-threads", throttled_cmd)
        self.assertEqual(throttled_cmd[throttled_cmd.index("-threads") + 1], "5")

        vt_cmd = slice_mod.build_slice_cmd(
            "/tmp/src.mp4", seg, encoder="videotoolbox", vt_quality=72, ffmpeg="ffmpeg"
        )
        self.assertEqual(
            vt_cmd,
            [
                "ffmpeg", "-n",
                "-hwaccel", "videotoolbox",
                "-ss", "10.5", "-to", "55.5",
                "-i", "/tmp/src.mp4",
                "-c:v", "h264_videotoolbox", "-q:v", "72", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "/tmp/out.mp4",
            ],
        )


class FastScanAndParallelSegmentTests(unittest.TestCase):
    def test_fast_scan_cmd_and_cpu_fallback(self):
        rules = {
            "scene_threshold": 0.35,
            "freeze_noise_db": -60,
            "freeze_min_seconds": 0.7,
            "black_min_seconds": 0.3,
        }
        hw_cmd = select_candidates.build_fast_scan_cmd(
            "/tmp/src.mp4", 0.0, 120.0, rules, use_hwaccel=True, ffmpeg="ffmpeg"
        )
        self.assertIn("-hwaccel", hw_cmd)
        self.assertIn("videotoolbox", hw_cmd)
        fc = hw_cmd[hw_cmd.index("-filter_complex") + 1]
        self.assertIn("scale=480:-2,split=2", fc)
        self.assertIn("gt(scene,0.35)", fc)
        self.assertIn("freezedetect=n=-60dB:d=0.7", fc)
        self.assertIn("blackdetect=d=0.3:pix_th=0.10", fc)

        cpu_cmd = select_candidates.build_fast_scan_cmd(
            "/tmp/src.mp4", 0.0, 120.0, rules, use_hwaccel=False, ffmpeg="ffmpeg"
        )
        self.assertNotIn("-hwaccel", cpu_cmd)

        # Simulate hardware decode error -> automatic graceful CPU fallback
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if "-hwaccel" in cmd:
                return SimpleNamespace(returncode=1, stderr="vt decoder error")
            return SimpleNamespace(returncode=0, stderr="showinfo pts_time:12.5\n")

        with patch.object(select_candidates, "has_videotoolbox_decoder", return_value=True), \
             patch.object(select_candidates.subprocess, "run", side_effect=fake_run):
            log, backend = select_candidates.ffmpeg_fast_scan("/tmp/src.mp4", 0.0, 60.0, rules)
            self.assertEqual(backend, "cpu_fallback")
            self.assertIn("pts_time:12.5", log)
            self.assertEqual(len(calls), 2)
            self.assertIn("-hwaccel", calls[0])
            self.assertNotIn("-hwaccel", calls[1])

    def test_scan_long_parallel_determinism_and_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "long.mp4"
            rules = root / "rules.json"
            source.write_bytes(b"mock-long-video")
            rules.write_text(json.dumps({"max_seconds": 45}), encoding="utf-8")

            # Introduce inverted completion timing so later segments finish first under concurrency
            def fake_scan(args):
                delay = 0.06 if args.scan_start == 0.0 else (0.03 if args.scan_start == 60.0 else 0.0)
                time.sleep(delay)
                directory = Path(args.out)
                directory.mkdir()
                # Create an overlapping boundary candidate at 60..95 across segment 1 & 2
                cands = [{"id": 1, "start": args.scan_start, "end": args.scan_start + 35}]
                if args.scan_start == 0.0:
                    cands.append({"id": 2, "start": 60.2, "end": 95.1})
                report = {
                    "source": str(source.resolve()),
                    "scan_start": args.scan_start,
                    "scan_seconds": args.scan_seconds,
                    "scan_mode": getattr(args, "scan_mode", "native"),
                    "candidates": cands,
                }
                (directory / "candidates.json").write_text(json.dumps(report), encoding="utf-8")
                return report

            serial = scan_long.run(
                source, rules, root / "serial",
                segment_seconds=60, scanner=fake_scan, prober=lambda _: (195, 1920, 1080),
                workers=1, scan_mode="fast",
            )
            parallel = scan_long.run(
                source, rules, root / "parallel",
                segment_seconds=60, scanner=fake_scan, prober=lambda _: (195, 1920, 1080),
                workers=3, scan_mode="fast",
            )
            self.assertEqual(serial["covered_intervals"], parallel["covered_intervals"])
            self.assertEqual(serial["candidates"], parallel["candidates"])
            self.assertEqual([c["id"] for c in parallel["candidates"]], [1, 2, 3])
            # Deduplication kept segment 1's candidate at 60.2..95.1 instead of segment 2's 60.0..95.0
            self.assertEqual(parallel["candidates"][1]["segment"], 1)

            # Resuming parallel output with workers=2 resumes all 3 segments
            resumed = scan_long.run(
                source, rules, root / "parallel",
                segment_seconds=60, scanner=fake_scan, prober=lambda _: (195, 1920, 1080),
                workers=2, scan_mode="fast",
            )
            self.assertEqual(resumed["segments_resumed"], 3)
            self.assertEqual(resumed["candidates"], parallel["candidates"])

            # Mode mismatch rejects resume into same directory
            with self.assertRaises(ValueError):
                scan_long.run(
                    source, rules, root / "parallel",
                    segment_seconds=60, scanner=fake_scan, prober=lambda _: (195, 1920, 1080),
                    workers=1, scan_mode="native",
                )

    def test_real_fast_scan_detects_jump_cut_and_parallel_preview_and_review(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            # 1) Jump cut at t=20s should block any 30s candidate in fast-scan mode
            jump_src = p / "jump.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc2=size=320x240:rate=5:duration=40",
                    "-vf", "drawbox=color=red:t=fill:enable='gte(t,20)'",
                    "-c:v", "libx264", "-preset", "ultrafast", str(jump_src),
                ],
                check=True, timeout=60,
            )
            rules = json.loads((ROOT / "config/selection-rules.example.json").read_text(encoding="utf-8"))
            rules["min_short_side"] = 100
            rule_path = p / "rules.json"
            rule_path.write_text(json.dumps(rules), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts/select_candidates.py"), "scan",
                    "--input", str(jump_src), "--rules", str(rule_path),
                    "--out", str(p / "fast-jump"), "--scan-seconds", "40",
                    "--fast-scan", "--workers", "2",
                ],
                check=True, capture_output=True, timeout=60,
            )
            jump_report = json.loads((p / "fast-jump/candidates.json").read_text(encoding="utf-8"))
            self.assertEqual(jump_report["scan_mode"], "fast")
            self.assertGreaterEqual(jump_report["detected_scene_cuts"], 1)
            self.assertEqual(jump_report["candidates"], [])

            # 2) Clean 70s motion video -> 2 candidates -> parallel preview frames + parallel review render
            clean_src = p / "clean.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", "testsrc2=size=320x240:rate=5:duration=70",
                    "-c:v", "libx264", "-preset", "ultrafast", str(clean_src),
                ],
                check=True, timeout=60,
            )
            rules["scene_threshold"] = 0.99
            rule_path.write_text(json.dumps(rules), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts/select_candidates.py"), "scan",
                    "--input", str(clean_src), "--rules", str(rule_path),
                    "--out", str(p / "fast-clean"), "--fast-scan", "--workers", "4",
                ],
                check=True, capture_output=True, timeout=60,
            )
            clean_report = json.loads((p / "fast-clean/candidates.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(clean_report["candidates"]), 2)
            for idx, cand in enumerate(clean_report["candidates"], 1):
                self.assertEqual(cand["id"], idx)
                self.assertEqual(len(cand["preview_frames"]), 5)
                self.assertTrue(all(Path(f).is_file() for f in cand["preview_frames"]))

            subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts/select_candidates.py"), "review",
                    "--candidates", str(p / "fast-clean/candidates.json"),
                    "--candidate-id", "1", "2",
                    "--out", str(p / "review-out"), "--workers", "2",
                ],
                check=True, capture_output=True, timeout=90,
            )
            review_data = json.loads((p / "review-out/review.json").read_text(encoding="utf-8"))
            self.assertEqual([r["candidate_id"] for r in review_data["reviews"]], [1, 2])
            self.assertTrue(all(Path(r["preview_video"]).is_file() for r in review_data["reviews"]))


class QcAndPipelineTests(unittest.TestCase):
    def test_hd_defects_detects_freeze_black_and_passes_clean_clip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            clean = p / "clean.mp4"
            frozen = p / "frozen.mp4"
            black = p / "black.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24:duration=3",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(clean),
                ],
                check=True, timeout=60,
            )
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=24:d=3",
                    "-c:v", "libx264", "-preset", "ultrafast", str(frozen),
                ],
                check=True, timeout=60,
            )
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=24:duration=3",
                    "-vf", "drawbox=color=black:t=fill:enable='between(t,1.0,1.8)'",
                    "-c:v", "libx264", "-preset", "ultrafast", str(black),
                ],
                check=True, timeout=60,
            )

            # Default check_output has no hd_defects key (100% backward compat)
            default_res = check_output.inspect(clean)
            self.assertEqual(default_res["decode"], "PASS")
            self.assertNotIn("hd_defects", default_res)

            # Clean clip passes --hd-defects
            clean_res = check_output.inspect(clean, hd_defects=True)
            self.assertEqual(clean_res["hd_defects"]["status"], "PASS")
            self.assertEqual(clean_res["hd_defects"]["freeze_count"], 0)
            self.assertEqual(clean_res["hd_defects"]["black_count"], 0)

            # Frozen clip fails --hd-defects
            frozen_proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts/check_output.py"), "--input", str(frozen), "--hd-defects"],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(frozen_proc.returncode, 2)
            frozen_res = json.loads(frozen_proc.stdout)
            self.assertEqual(frozen_res["hd_defects"]["status"], "FAIL")
            self.assertGreaterEqual(frozen_res["hd_defects"]["freeze_count"], 1)

            # Black segment clip fails --hd-defects
            black_res = check_output.inspect(black, hd_defects=True)
            self.assertEqual(black_res["hd_defects"]["status"], "FAIL")
            self.assertGreaterEqual(black_res["hd_defects"]["black_count"], 1)

            # Batch concurrent QC via CLI --inputs --workers 2 --hd-defects
            batch_proc = subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts/check_output.py"),
                    "--inputs", str(clean), str(black),
                    "--hd-defects", "--workers", "2",
                ],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(batch_proc.returncode, 2)
            batch_data = json.loads(batch_proc.stdout)
            self.assertEqual(batch_data["status"], "FAIL")
            self.assertEqual(batch_data["total"], 2)
            self.assertEqual(batch_data["passed"], 1)
            self.assertEqual(batch_data["failed"], 1)

    def test_producer_consumer_pipeline_overlaps_qc_with_slicing(self):
        qc1_started = threading.Event()
        slice2_finished_after_qc1_started = False

        def fake_slice(source, seg, encoder, vt_quality, threads):
            nonlocal slice2_finished_after_qc1_started
            if seg["index"] == 1:
                time.sleep(0.02)
            else:
                # Wait briefly for seg 1's QC to start while seg 2 is still encoding
                slice2_finished_after_qc1_started = qc1_started.wait(timeout=2.0)
            return 35.0, "3840x2160"

        def fake_qc(path, **kwargs):
            if "seg-01" in str(path):
                qc1_started.set()
                time.sleep(0.05)
            return {
                "file": str(path),
                "sha256": f"hash-{path.name}",
                "duration_s": 35.0,
                "video": {"codec_type": "video"},
                "audio": {"codec_type": "audio"},
                "decode": "PASS",
                "decode_error": "",
                "hd_defects": {
                    "checked": True, "hwaccel": "none", "freezes": [], "blacks": [],
                    "freeze_count": 0, "black_count": 0, "status": "PASS",
                },
            }

        manifest = {
            "source": "/tmp/src.mp4",
            "cuts_file": "/tmp/cuts.json",
            "segments": [
                {"index": 1, "label": "a", "note": "", "start": 0.0, "end": 35.0, "file": "/tmp/seg-01-a.mp4"},
                {"index": 2, "label": "b", "note": "", "start": 40.0, "end": 75.0, "file": "/tmp/seg-02-b.mp4"},
            ],
        }
        updated, ok = slice_mod.execute_slice_manifest(
            Path("/tmp/src.mp4"), manifest,
            encoder="libx264", workers=1, with_qc=True, qc_workers=2,
            slice_runner=fake_slice, qc_runner=fake_qc,
        )
        self.assertTrue(ok)
        self.assertTrue(slice2_finished_after_qc1_started, "QC for seg 1 must overlap with slicing of seg 2")
        self.assertEqual(updated["qc_summary"]["status"], "PASS")
        self.assertEqual(updated["qc_summary"]["passed"], 2)
        self.assertEqual(updated["segments"][0]["sha256"], "hash-seg-01-a.mp4")

    def test_pipeline_qc_failure_propagates_to_manifest_and_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            # 1) Unit-level pipeline error propagation
            def fake_slice(source, seg, encoder, vt_quality, threads):
                return 3.0, "320x240"

            def fake_qc(path, **kwargs):
                is_bad = "seg-02" in str(path)
                return {
                    "file": str(path),
                    "sha256": f"hash-{path.name}",
                    "duration_s": 3.0,
                    "video": {"codec_type": "video"},
                    "audio": {"codec_type": "audio"},
                    "decode": "PASS",
                    "decode_error": "",
                    "hd_defects": {
                        "checked": True, "hwaccel": "none",
                        "freezes": [{"start": 0.0, "end": 2.0, "duration": 2.0}] if is_bad else [],
                        "blacks": [],
                        "freeze_count": 1 if is_bad else 0,
                        "black_count": 0,
                        "status": "FAIL" if is_bad else "PASS",
                    },
                }

            manifest = {
                "source": str(p / "src.mp4"),
                "cuts_file": str(p / "cuts.json"),
                "segments": [
                    {"index": 1, "label": "ok", "note": "", "start": 0.0, "end": 3.0, "file": str(p / "seg-01-ok.mp4")},
                    {"index": 2, "label": "bad", "note": "", "start": 3.0, "end": 6.0, "file": str(p / "seg-02-bad.mp4")},
                ],
            }
            updated, ok = slice_mod.execute_slice_manifest(
                p / "src.mp4", manifest,
                encoder="libx264", workers=1, with_qc=True, qc_workers=2,
                slice_runner=fake_slice, qc_runner=fake_qc,
            )
            self.assertFalse(ok)
            self.assertEqual(updated["qc_summary"]["status"], "FAIL")
            self.assertEqual(updated["qc_summary"]["passed"], 1)
            self.assertEqual(updated["qc_summary"]["failed"], 1)
            self.assertIn("freeze_detected(1)", updated["qc_summary"]["failures"][0]["reasons"])

            # 2) Real CLI slice.py --with-qc on a frozen video -> writes manifest.json and exits 2
            frozen = p / "frozen.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=24:d=3",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(frozen),
                ],
                check=True, timeout=60,
            )
            cuts = p / "cuts.json"
            cuts.write_text(json.dumps([{"start": 0.2, "end": 2.4, "label": "frozen"}]), encoding="utf-8")
            out_dir = p / "slice-out"
            proc = subprocess.run(
                [
                    sys.executable, str(ROOT / "scripts/slice.py"),
                    "--input", str(frozen), "--cuts", str(cuts), "--out", str(out_dir),
                    "--with-qc", "--qc-workers", "1",
                ],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(proc.returncode, 2)
            persisted = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(persisted["qc_summary"]["status"], "FAIL")
            self.assertEqual(persisted["qc_summary"]["failed"], 1)

    def test_batch_clips_export_forwards_options_and_propagates_qc_errors(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            rep = str(p / "a.json")
            batch_file = p / "batch.json"
            batch_file.write_text(json.dumps({
                "count": 2, "per_video": 2,
                "sources": [{"source": "a.mp4", "report": rep}],
            }), encoding="utf-8")
            sel_file = p / "sel.json"
            sel_file.write_text(json.dumps([
                {"report": rep, "candidate_ids": [1, 2], "review_file": "review.json"}
            ]), encoding="utf-8")

            def fake_choose(args):
                Path(args.out).write_text(json.dumps([
                    {"start": 0, "end": 35}, {"start": 40, "end": 75}
                ]), encoding="utf-8")

            recorded_cmds = []

            def fake_subproc_fail(cmd, **kwargs):
                recorded_cmds.append(cmd)
                target = Path(cmd[cmd.index("--out") + 1])
                target.mkdir(parents=True, exist_ok=True)
                (target / "manifest.json").write_text(json.dumps({
                    "qc_summary": {
                        "enabled": True, "status": "FAIL", "total": 2, "passed": 1, "failed": 1,
                        "failures": [{"index": 2, "label": "seg-2", "file": "seg2.mp4", "reasons": ["black_detected(1)"]}],
                    }
                }), encoding="utf-8")
                return SimpleNamespace(returncode=2, stdout="", stderr="1 clip failed QC")

            with patch.object(batch_clips, "choose", side_effect=fake_choose), \
                 patch.object(batch_clips.subprocess, "run", side_effect=fake_subproc_fail):
                with self.assertRaises(RuntimeError):
                    batch_clips.export(
                        batch_file, sel_file, p / "out-qc",
                        encoder="auto", workers=2, with_qc=True, qc_workers=3,
                    )

            self.assertEqual(len(recorded_cmds), 1)
            cmd = recorded_cmds[0]
            self.assertIn("--encoder", cmd)
            self.assertIn("auto", cmd)
            self.assertIn("--workers", cmd)
            self.assertIn("2", cmd)
            self.assertIn("--with-qc", cmd)
            self.assertIn("--qc-workers", cmd)
            self.assertIn("3", cmd)

            receipt = json.loads((p / "out-qc/batch-result.json").read_text(encoding="utf-8"))
            self.assertEqual(receipt["qc_summary"]["status"], "FAIL")
            self.assertEqual(receipt["qc_summary"]["failed_clips"], 1)

    def test_workflow_passthrough_for_new_flags(self):
        # Verify workflow.py passes new flags through cleanly via --help
        for stage in ("scan", "scan-long", "slice", "batch-clips", "qc"):
            proc = subprocess.run(
                [sys.executable, str(ROOT / "workflow.py"), stage, "--help"],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"workflow.py {stage} --help failed: {proc.stderr}")
        slice_help = subprocess.run(
            [sys.executable, str(ROOT / "workflow.py"), "slice", "--help"],
            capture_output=True, text=True, timeout=30,
        ).stdout
        for flag in ("--encoder", "--vt-quality", "--workers", "--with-qc", "--qc-workers"):
            self.assertIn(flag, slice_help)
        qc_help = subprocess.run(
            [sys.executable, str(ROOT / "workflow.py"), "qc", "--help"],
            capture_output=True, text=True, timeout=30,
        ).stdout
        for flag in ("--hd-defects", "--workers", "--hwaccel"):
            self.assertIn(flag, qc_help)


if __name__ == "__main__":
    unittest.main()
