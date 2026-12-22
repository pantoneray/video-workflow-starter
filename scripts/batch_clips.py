"""Folder scanning and reviewed batch export, reusing existing stages."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from scan_long import MAX_SEGMENT_WORKERS, run
from select_candidates import choose
from slice import probe_video

ROOT = Path(__file__).resolve().parent


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def scan_folder(folder, out, rules, count, workers=1, per_video=0, order='quality',
                scan_mode='native', fast_scan=False, segment_workers=1):
    folder, out = Path(folder).resolve(), Path(out).resolve()
    effective_mode = 'fast' if fast_scan else (scan_mode or 'native')
    segment_workers = int(segment_workers)
    if (not folder.is_dir() or count < 1 or not 1 <= workers <= 4 or per_video < 0
            or effective_mode not in ('native', 'fast') or not 1 <= segment_workers <= MAX_SEGMENT_WORKERS):
        raise ValueError('Invalid folder, count, workers (1–4), per-video limit, scan_mode, or segment_workers')
    if out == folder or folder in out.parents:
        raise ValueError('Output must be outside the source folder')
    sources, errors = [], []
    for p in sorted(folder.rglob('*')):
        if p.is_file() and p.suffix.lower() in {'.mp4', '.mov', '.mkv', '.m4v', '.avi', '.webm'}:
            try:
                duration, w, h = probe_video(p)
                sources.append({'source': str(p), 'duration': duration, 'pixels': w * h, 'short_side': min(w, h)})
            except Exception as e:
                errors.append({'source': str(p), 'error': str(e)})
    if order == 'quality':
        sources.sort(key=lambda s: (-s['short_side'], -s['pixels'], s['source']))
    out.mkdir(parents=True, exist_ok=False)
    manifest = {'count': count, 'per_video': per_video, 'order': order, 'workers': workers,
                'scan_mode': effective_mode, 'segment_workers': segment_workers,
                'sources': sources, 'errors': errors,
                'note': 'Resolution priority is only a proxy; actual clarity and actions require continuous visual review.'}
    save(out / 'batch.json', manifest)

    def work(pair):
        i, s = pair
        target = out / f'video-{i:04d}'
        try:
            if effective_mode == 'native' and segment_workers == 1:
                report = run(s['source'], rules, target)
            else:
                report = run(s['source'], rules, target, workers=segment_workers, scan_mode=effective_mode)
            return dict(s, report=str((target / 'coverage.json').resolve()),
                        candidates=len(report['candidates']), state='awaiting_review')
        except Exception as e:
            return dict(s, state='failed', error=str(e))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        manifest['sources'] = list(pool.map(work, enumerate(sources, 1)))
    save(out / 'batch.json', manifest)
    return manifest


def build_export_slice_cmd(source, cuts, target, *, encoder='libx264', workers=None,
                           vt_quality=70, with_qc=False, qc_workers=2, qc_hwaccel='none'):
    cmd = [sys.executable, str(ROOT / 'slice.py'), '--input', source, '--cuts', str(cuts), '--out', str(target)]
    if encoder and encoder != 'libx264':
        cmd += ['--encoder', encoder]
    if vt_quality is not None and int(vt_quality) != 70:
        cmd += ['--vt-quality', str(int(vt_quality))]
    if workers is not None:
        cmd += ['--workers', str(int(workers))]
    if with_qc:
        cmd += ['--with-qc']
        if qc_workers is not None and int(qc_workers) != 2:
            cmd += ['--qc-workers', str(int(qc_workers))]
        if qc_hwaccel and qc_hwaccel != 'none':
            cmd += ['--qc-hwaccel', qc_hwaccel]
    return cmd


def export(batch, selections, out, encoder='libx264', workers=None, vt_quality=70,
           with_qc=False, qc_workers=2, qc_hwaccel='none'):
    batch = Path(batch).resolve()
    data = json.loads(batch.read_text(encoding='utf-8'))
    entries = json.loads(Path(selections).read_text(encoding='utf-8'))
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    allowed = {str(Path(s['report']).resolve()): s for s in data['sources'] if s.get('report')}
    by_report = {}
    for entry in entries:
        key = str(Path(entry['report']).resolve())
        if key not in allowed or key in by_report:
            raise ValueError('Unknown or duplicate source report')
        by_report[key] = entry
    plans = []
    remaining = data['count']
    # Validate every selected review before rendering any media.
    for source_index, (key, s) in enumerate(allowed.items()):
        if key not in by_report:
            continue
        e = by_report[key]
        ids = e['candidate_ids']
        cuts = out / f'validated-{source_index:04d}.json'
        choose(SimpleNamespace(candidates=key, candidate_id=ids, review_file=e['review_file'],
                               visual_reviewed=True, out=str(cuts)))
        validated = json.loads(cuts.read_text(encoding='utf-8'))
        limit = min(remaining, data['per_video'] or remaining)
        selected = validated[:limit]
        if selected:
            save(cuts, selected)
            plans.append((s['source'], cuts, len(selected)))
            remaining -= len(selected)

    results = []
    qc_failures = []
    export_errors = []
    for i, (source, cuts, n) in enumerate(plans, 1):
        target = out / f'video-{i:04d}'
        cmd = build_export_slice_cmd(
            source, cuts, target,
            encoder=encoder, workers=workers, vt_quality=vt_quality,
            with_qc=with_qc, qc_workers=qc_workers, qc_hwaccel=qc_hwaccel,
        )
        timeout = max(3600, n * 3600)
        if not with_qc:
            subprocess.run(cmd, check=True, timeout=timeout, stdout=subprocess.DEVNULL)
            results.append({'source': source, 'manifest': str(target / 'manifest.json'), 'count': n})
            continue

        proc = subprocess.run(cmd, timeout=timeout, capture_output=True, text=True)
        manifest_path = target / 'manifest.json'
        item_result = {'source': source, 'manifest': str(manifest_path), 'count': n}
        if manifest_path.is_file():
            manifest_data = json.loads(manifest_path.read_text(encoding='utf-8'))
            qc_summary = manifest_data.get('qc_summary')
            if qc_summary:
                item_result['qc_summary'] = qc_summary
                for fail in qc_summary.get('failures', []):
                    qc_failures.append({'source': source, **fail})
        if proc.returncode != 0:
            item_result['status'] = 'failed'
            err_msg = (proc.stderr or proc.stdout or f'slice exited with {proc.returncode}').strip()[-400:]
            item_result['error'] = err_msg
            export_errors.append({'source': source, 'returncode': proc.returncode, 'error': err_msg})
        else:
            item_result['status'] = 'ok'
        results.append(item_result)

    receipt = {
        'requested': data['count'],
        'exported': sum(x['count'] for x in results if x.get('status', 'ok') == 'ok'),
        'shortfall': remaining,
        'results': results,
    }
    if encoder != 'libx264' or workers is not None or with_qc:
        receipt['encoder'] = encoder
        if workers is not None:
            receipt['workers'] = workers
    if with_qc:
        receipt['qc_summary'] = {
            'enabled': True,
            'status': 'PASS' if (not qc_failures and not export_errors) else 'FAIL',
            'failed_clips': len(qc_failures),
            'failed_videos': len(export_errors),
            'failures': qc_failures,
            'errors': export_errors,
        }
    save(out / 'batch-result.json', receipt)
    if with_qc and (qc_failures or export_errors):
        raise RuntimeError(
            f"批量导出/质检存在失败：{len(qc_failures)} 条切片未通过质检，{len(export_errors)} 路导出异常；详见 {out / 'batch-result.json'}"
        )
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    s = sub.add_parser('scan')
    s.add_argument('--folder', required=True)
    s.add_argument('--out', required=True)
    s.add_argument('--rules', required=True)
    s.add_argument('--count', type=int, required=True)
    s.add_argument('--workers', type=int, default=1)
    s.add_argument('--per-video', type=int, default=0)
    s.add_argument('--order', choices=['quality', 'name'], default='quality')
    s.add_argument('--scan-mode', choices=['native', 'fast'], default='native')
    s.add_argument('--fast-scan', action='store_true')
    s.add_argument('--segment-workers', type=int, default=1)

    s = sub.add_parser('export')
    s.add_argument('--batch', required=True)
    s.add_argument('--selections', required=True)
    s.add_argument('--out', required=True)
    s.add_argument('--encoder', choices=['auto', 'libx264', 'videotoolbox'], default='libx264')
    s.add_argument('--vt-quality', type=int, default=70)
    s.add_argument('--workers', type=int, default=None)
    s.add_argument('--with-qc', action='store_true')
    s.add_argument('--qc-workers', type=int, default=2)
    s.add_argument('--qc-hwaccel', choices=['none', 'auto', 'videotoolbox'], default='none')

    a = vars(p.parse_args())
    action = a.pop('action')
    try:
        result = scan_folder(**a) if action == 'scan' else export(**a)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.stderr.write(str(exc) + '\n')
        raise SystemExit(2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
