#!/usr/bin/env python3
"""Shared FFmpeg binary lookup and macOS VideoToolbox capability detection."""
from functools import lru_cache
import os
from pathlib import Path
import shutil
import subprocess
import sys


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


def is_macos():
    return sys.platform == "darwin"


@lru_cache(maxsize=8)
def _probe_hwaccels(platform_name, ffmpeg_path):
    if platform_name != "darwin":
        return frozenset()
    try:
        res = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-hwaccels"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    if res.returncode != 0:
        return frozenset()
    methods = set()
    for line in res.stdout.splitlines():
        token = line.strip().lower()
        if token and not token.startswith("hardware acceleration"):
            methods.add(token)
    return frozenset(methods)


@lru_cache(maxsize=16)
def _probe_encoder(platform_name, ffmpeg_path, encoder_name):
    if platform_name != "darwin":
        return False
    try:
        res = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if res.returncode != 0:
        return False
    for line in res.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == encoder_name:
            return True
    return False


def clear_hwaccel_cache():
    _probe_hwaccels.cache_clear()
    _probe_encoder.cache_clear()


def has_videotoolbox_decoder(ffmpeg=None):
    if not is_macos():
        return False
    return "videotoolbox" in _probe_hwaccels(sys.platform, ffmpeg or ffmpeg_bin())


def has_videotoolbox_encoder(encoder="h264_videotoolbox", ffmpeg=None):
    if not is_macos():
        return False
    return _probe_encoder(sys.platform, ffmpeg or ffmpeg_bin(), encoder)


def resolve_slice_encoder(requested="libx264", ffmpeg=None):
    if requested == "libx264":
        return "libx264"
    if requested == "auto":
        return "videotoolbox" if has_videotoolbox_encoder("h264_videotoolbox", ffmpeg) else "libx264"
    if requested == "videotoolbox":
        if not has_videotoolbox_encoder("h264_videotoolbox", ffmpeg):
            raise RuntimeError(
                "当前环境不支持 h264_videotoolbox 硬件编码器；请改用 --encoder auto 或 --encoder libx264"
            )
        return "videotoolbox"
    raise ValueError(f"不支持的编码器选项：{requested}")


def plan_slice_execution(encoder, requested_workers=None, cpu_count=None):
    """Return (effective_workers, libx264_threads) with anti-contention safeguards.

    - Software libx264 defaults to 1 serial worker (no CPU contention).
      If multiple workers are explicitly requested, workers are bounded by
      available CPU cores and each process gets an explicit `-threads` cap.
    - Hardware VideoToolbox defaults to 2 concurrent workers (offloaded from
      CPU) and allows up to 4 workers without competing with CPU cores.
    """
    cores = max(1, int(cpu_count if cpu_count is not None else (os.cpu_count() or 4)))
    if requested_workers is not None:
        requested_workers = int(requested_workers)
        if requested_workers < 1:
            raise ValueError("--workers 必须为正整数")

    if encoder == "videotoolbox":
        effective_workers = 2 if requested_workers is None else min(requested_workers, 4)
        return effective_workers, None

    if encoder == "libx264":
        if requested_workers is None or requested_workers == 1:
            return 1, None
        max_sw_workers = max(1, min(4, cores // 4))
        effective_workers = min(requested_workers, max_sw_workers)
        if effective_workers <= 1:
            return 1, None
        per_proc_threads = max(1, cores // effective_workers)
        return effective_workers, per_proc_threads

    raise ValueError(f"未知的编码器：{encoder}")
