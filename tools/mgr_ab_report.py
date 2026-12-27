#!/usr/bin/env python3
"""Summarise the port's in-run A/B lines and compare heavy gameplay seconds between runs.

Two modes:
  mgr_ab_report.py mgr_005.log [mgr_006.log ...]
      Read the "[renut A/B] ... on ...; off ..." lines (written when banjo_renut_ab_target is set)
      and print each window plus the accumulated on/off frame rate, render-thread and GPU time.

  mgr_ab_report.py --compare on.log off.log [--min-draws 300]
      Read the per-interval "[renut] N s: ... game frames (X fps) ... render thread busy ... GPU ...;
      D draws" lines and average the seconds whose draws/frame is at least --min-draws (the
      draw-heavy cut scene; the baseline is ~6 draws/frame). Works for several logs side by side.

No external packages; a log is read as text. See tools/mgr_ab_config.py for the diagnostic config.
"""
import argparse
import glob
import os
import re
import sys

TIMESTAMP = r'^\[(?P<ts>[0-9\- :.]+)\]'
AB_RE = re.compile(
    TIMESTAMP + r'.*?\[renut A/B\] (?P<name>.+?) \(target (?P<target>\d+)\): '
    r'on (?P<on_fps>[\d.]+) fps, render thread (?P<on_r>[\d.]+) ms a frame, GPU (?P<on_g>[\d.]+) ms a frame '
    r'\((?P<on_s>[\d.]+) s\); off (?P<off_fps>[\d.]+) fps, render thread (?P<off_r>[\d.]+) ms a frame, '
    r'GPU (?P<off_g>[\d.]+) ms a frame \((?P<off_s>[\d.]+) s\)')
STATS_RE = re.compile(TIMESTAMP + r'.*?\[renut\] (?P<since>[\d.]+) s: (?P<frames>\d+) game frames '
                      r'\((?P<fps>[\d.]+) fps\)')
RENDER_RE = re.compile(r'render thread busy ([\d.]+) ms a frame \((\d+) frames\)')
GPU_RE = re.compile(r'GPU ([\d.]+) ms a frame \((\d+) frames\)')
DRAWS_RE = re.compile(r'; (\d+) draws,')
BENCH_RE = re.compile(r'^\[[^\]]+\].*?\[bench\] (?P<text>.*)$')


def find_logs(items):
    out = []
    for item in items:
        if os.path.isdir(item):
            out += sorted(glob.glob(os.path.join(item, 'mgr_*.log')))
        else:
            out += glob.glob(item) or [item]
    return out


def read_ab(path):
    rows = []
    for line in open(path, encoding='utf-8', errors='replace'):
        m = AB_RE.match(line)
        if not m:
            continue
        d = {k: (float(v) if k not in ('ts', 'name', 'target') else v) for k, v in m.groupdict().items()}
        d['target'] = int(d['target'])
        rows.append(d)
    return rows


def report_ab(paths, min_half=1.0):
    for path in paths:
        rows = read_ab(path)
        print(f'== {path}: {len(rows)} [renut A/B] line(s)')
        if not rows:
            continue
        groups = {}
        for r in rows:
            groups.setdefault((r['target'], r['name']), []).append(r)
        for (target, name), rs in sorted(groups.items()):
            full = [r for r in rs if r['on_s'] >= min_half and r['off_s'] >= min_half]
            skipped = len(rs) - len(full)
            print(f'-- target {target} {name}: {len(full)} full window(s)' + (f', {skipped} partial skipped' if skipped else ''))
            print('   time      on_fps off_fps  delta   on_r/off_r ms   on_g/off_g ms   on/off seconds')
            for r in full:
                delta = (r['on_fps'] / r['off_fps'] - 1.0) * 100.0 if r['off_fps'] > 0 else 0.0
                t = r['ts'][11:19]
                print(f"   {t}  {r['on_fps']:6.2f} {r['off_fps']:6.2f}  {delta:+6.1f}%   "
                      f"{r['on_r']:5.2f}/{r['off_r']:5.2f}     {r['on_g']:5.2f}/{r['off_g']:5.2f}     "
                      f"{r['on_s']:.0f}/{r['off_s']:.0f}")
            if not full:
                continue

            def wavg(key_on, key_off):
                # render/GPU are per frame; weight by estimated frames = fps * seconds
                on_frames = sum(r['on_fps'] * r['on_s'] for r in full)
                off_frames = sum(r['off_fps'] * r['off_s'] for r in full)
                on = sum(r[key_on] * r['on_fps'] * r['on_s'] for r in full) / on_frames if on_frames else 0.0
                off = sum(r[key_off] * r['off_fps'] * r['off_s'] for r in full) / off_frames if off_frames else 0.0
                return on, off

            on_s = sum(r['on_s'] for r in full)
            off_s = sum(r['off_s'] for r in full)
            on_fps = sum(r['on_fps'] * r['on_s'] for r in full) / on_s if on_s else 0.0
            off_fps = sum(r['off_fps'] * r['off_s'] for r in full) / off_s if off_s else 0.0
            on_r, off_r = wavg('on_r', 'off_r')
            on_g, off_g = wavg('on_g', 'off_g')
            delta = (on_fps / off_fps - 1.0) * 100.0 if off_fps > 0 else 0.0
            print(f'   TOTAL on : {on_fps:6.2f} fps, render {on_r:5.2f} ms, GPU {on_g:5.2f} ms  ({on_s:.0f} s)')
            print(f'   TOTAL off: {off_fps:6.2f} fps, render {off_r:5.2f} ms, GPU {off_g:5.2f} ms  ({off_s:.0f} s)')
            print(f'   on vs off: {on_fps - off_fps:+6.2f} fps ({delta:+5.1f}%), render {on_r - off_r:+5.2f} ms, '
                  f'GPU {on_g - off_g:+5.2f} ms\n')


def read_stats(path, min_draws):
    rows = []
    for line in open(path, encoding='utf-8', errors='replace'):
        m = STATS_RE.match(line)
        if not m:
            continue
        d = m.groupdict()
        r = RENDER_RE.search(line)
        g = GPU_RE.search(line)
        dr = DRAWS_RE.search(line)
        if not (r and g and dr):
            continue
        frames = int(d['frames'])
        seconds = float(d['since'])
        if frames <= 0 or seconds <= 0:
            continue
        rows.append({'seconds': seconds, 'frames': frames, 'fps': float(d['fps']),
                     'render': float(r.group(1)), 'gpu': float(g.group(1)),
                     'render_n': int(r.group(2)), 'gpu_n': int(g.group(2)),
                     'draws': int(dr.group(1)), 'draws_frame': int(dr.group(1)) / frames})
    return rows


def summarize_stats(path, rows):
    seconds = sum(r['seconds'] for r in rows)
    frames = sum(r['frames'] for r in rows)
    fps = frames / seconds if seconds else 0.0
    # The producer divides each timing total by its own frame count (render-thread frames vs GPU frames; GPU samples
    # arrive per completed slot and need not match the game-frame count), so weight by those counts, not by 'frames'.
    render_n = sum(r['render_n'] for r in rows)
    gpu_n = sum(r['gpu_n'] for r in rows)
    render = sum(r['render'] * r['render_n'] for r in rows) / render_n if render_n else 0.0
    gpu = sum(r['gpu'] * r['gpu_n'] for r in rows) / gpu_n if gpu_n else 0.0
    draws_frame = sum(r['draws'] for r in rows) / frames if frames else 0.0
    print(f'  {os.path.basename(path)}: {len(rows)} interval(s), {seconds:.0f} s, {frames} frames; '
          f'{fps:.2f} fps, render {render:.2f} ms, GPU {gpu:.2f} ms, {draws_frame:.0f} draws/frame')
    return {'fps': fps, 'render': render, 'gpu': gpu, 'draws_frame': draws_frame, 'seconds': seconds, 'rows': len(rows)}


def compare(logs, min_draws):
    sums = []
    for path in logs:
        rows = [r for r in read_stats(path, min_draws) if r['draws_frame'] >= min_draws]
        print(f'== {path}: heavy interval(s) with >= {min_draws} draws/frame')
        if not rows:
            print('  none (is this a diagnostic log with the per-interval "[renut] N s:" line?)')
            continue
        sums.append(summarize_stats(path, rows))
    if len(sums) >= 2:
        print('-- deltas against the first log:')
        base = sums[0]
        for s in sums[1:]:
            print(f"  {s['fps'] - base['fps']:+.2f} fps ({(s['fps']/base['fps']-1)*100:+.1f}%), "
                  f"render {s['render'] - base['render']:+.2f} ms, GPU {s['gpu'] - base['gpu']:+.2f} ms, "
                  f"draws/frame {s['draws_frame'] - base['draws_frame']:+.0f}")


def bench(lines):
    for path in lines:
        print(f'== {path}: [bench] lines')
        for line in open(path, encoding='utf-8', errors='replace'):
            m = BENCH_RE.match(line.rstrip('\n'))
            if m:
                print('  ' + m.group('text'))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('logs', nargs='+', help='mgr_*.log file(s) or a directory holding them')
    ap.add_argument('--compare', action='store_true', help='compare heavy seconds of the given runs instead of A/B lines')
    ap.add_argument('--min-draws', type=float, default=300.0, help='--compare: minimum draws per frame (default 300)')
    ap.add_argument('--min-half', type=float, default=1.0, help='A/B: skip halves shorter than this many seconds')
    ap.add_argument('--bench', action='store_true', help='print the [bench] startup microbenchmark lines of the logs')
    args = ap.parse_args()
    logs = find_logs(args.logs)
    if args.bench:
        bench(logs)
    elif args.compare:
        compare(logs, args.min_draws)
    else:
        report_ab(logs, args.min_half)
    return 0


if __name__ == '__main__':
    sys.exit(main())
