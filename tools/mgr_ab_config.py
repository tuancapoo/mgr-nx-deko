#!/usr/bin/env python3
"""Generate an in-run A/B diagnostic mgr.toml from app/mgr_deko_switch.toml.

The port's in-run A/B (banjo_renut_ab_target) switches one feature off and on every
banjo_renut_ab_s seconds and prints, once per banjo_renut_stats_s seconds, a line like

  [renut A/B] banjo_deko3d_auto_kick_draws (target 19): on 32.10 fps, render thread ...; off ...

This script writes a config that turns on info logging, the CPU stack sampler and the per-interval
statistics, and selects a target / half period. The game must be started with the resulting file as
mgr.toml. Keep banjo_renut_stats_s >= 2 * banjo_renut_ab_s so every A/B line holds whole halves.

Examples:
  python tools/mgr_ab_config.py --target 19 --out out/mgr_ab.toml
  python tools/mgr_ab_config.py --target 6  --ab-seconds 5 --stats-seconds 10 --out mgr.toml
  python tools/mgr_ab_config.py --list-targets
"""
import argparse
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = ROOT / 'app' / 'mgr_deko_switch.toml'

# Target numbers accepted by banjo_renut_ab_target in the Renut renderer (see banjo_renut_tuning.cpp).
TARGETS = {
    0: 'none (no in-run A/B)',
    1: 'banjo_renut_precise_barriers',
    2: 'render thread pin (banjo_ring_core)',
    3: 'banjo_renut_shared_dedupe',
    4: 'banjo_renut_push_point_only',
    5: 'banjo_renut_capture_pool',
    6: 'banjo_renut_exact_streams',
    7: 'banjo_gpu_bool_spec',
    8: 'banjo_gpu_blend_skip',
    9: 'banjo_gpu_tess_grid',
    11: 'banjo_gpu_depth_only',
    12: 'banjo_gpu_output_trim',
    13: 'banjo_gpu_depth_words_view',
    14: 'banjo_renut_record_worker',
    15: 'banjo_deko3d_light_branch',
    16: 'banjo_deko3d_gpr32',
    17: 'banjo_deko3d_skin_once',
    18: 'banjo_deko3d_eager_kicks',
    19: 'banjo_deko3d_auto_kick_draws',
    20: 'banjo_renut_exact_sample',
}

# For an in-run A/B to measure anything, the target feature must be enabled in its "on" half; the base config is
# what enables it (the off half turns it off). These are the cvars that gate each target, with the cvar's own default
# for a base that omits the key: (key, default, check, hint).
def _is_true(v):
    return v.strip().lower() == 'true'


def _nonneg_int(v):
    try:
        return int(v) >= 0
    except ValueError:
        return False


def _positive_int(v):
    try:
        return int(v) > 0
    except ValueError:
        return False


TARGET_REQUIREMENTS = {
    1: [('banjo_renut_precise_barriers', 'true', _is_true, 'true')],
    2: [('banjo_ring_core', '1', _nonneg_int, 'a core number (0-2), not -1 (unpinned)')],
    3: [('banjo_renut_shared_dedupe', 'true', _is_true, 'true')],
    4: [('banjo_renut_push_point_only', 'true', _is_true, 'true')],
    5: [('banjo_renut_capture_pool', 'true', _is_true, 'true')],
    6: [('banjo_renut_exact_streams', 'true', _is_true, 'true')],
    7: [('banjo_gpu_bool_spec', 'true', _is_true, 'true')],
    8: [('banjo_gpu_blend_skip', 'true', _is_true, 'true')],
    9: [('banjo_gpu_tess_grid', 'true', _is_true, 'true')],
    11: [('banjo_gpu_depth_only', 'true', _is_true, 'true')],
    12: [('banjo_gpu_output_trim', 'true', _is_true, 'true')],
    13: [('banjo_gpu_depth_words_view', 'true', _is_true, 'true')],
    14: [('banjo_renut_record_worker', 'true', _is_true, 'true')],
    15: [('banjo_deko3d_light_branch', 'false', _is_true, 'true (it is off by default)')],
    16: [('banjo_deko3d_gpr32', 'false', _is_true, 'true (it is off by default)')],
    17: [('banjo_deko3d_skin_once', 'false', _is_true, 'true (it is off by default)')],
    18: [('banjo_deko3d_eager_kicks', 'true', _is_true, 'true')],
    19: [('banjo_deko3d_auto_kick_draws', '0', _positive_int,
          'a positive draw count in the base config (e.g. 300); the generator does not choose one'),
         ('banjo_deko3d_eager_kicks', 'true', _is_true, 'true (auto-kick requires eager kicks)'),
         ('banjo_deko3d_kick_submit', 'true', _is_true, 'true (auto-kick requires kick submission)')],
    20: [('banjo_renut_exact_sample', 'false', _is_true,
          'true (set banjo_renut_exact_sample = true in the base config)'),
         ('banjo_renut_exact_streams', 'true', _is_true, 'true (the sampled check runs inside exact streams)')],
}


def set_key(text, key, value):
    """Replace key = ... if present, else append it."""
    pattern = re.compile(r'(?m)^[ \t]*' + re.escape(key) + r'\s*=.*$')
    line = f'{key} = {value}'
    if pattern.search(text):
        return pattern.sub(lambda _m: line, text)
    if not text.endswith('\n'):
        text += '\n'
    return text + line + '\n'


def config_value(text, key):
    """The effective value of a flat key in a generated config, unquoted."""
    m = re.search(r'(?m)^[ \t]*' + re.escape(key) + r'[ \t]*=[ \t]*([^#\n]*?)[ \t]*(?:#.*)?$', text)
    if not m:
        return None
    value = m.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '\'"':
        value = value[1:-1]
    return value


def validate_target(text, target):
    """Warn when the target's feature stays off in the 'on' half, so the report would compare identical states."""
    warnings = []
    for key, default, check, hint in TARGET_REQUIREMENTS.get(target, ()):
        value = config_value(text, key)
        if value is None:
            value = default
        if not check(value):
            warnings.append(f'warning: A/B target {target} ({TARGETS[target]}) will be inactive in its on half: '
                            f'{key} is {value!r}, needs {hint}')
    return warnings


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--target', type=int, default=19, help='banjo_renut_ab_target number (default 19 = auto-kick)')
    ap.add_argument('--ab-seconds', type=int, default=5, help='half period of the A/B (default 5 s)')
    ap.add_argument('--stats-seconds', type=int, default=10, help='[renut] and [renut A/B] report interval (default 10 s)')
    ap.add_argument('--base', default=str(BASE), help='base normal config (default app/mgr_deko_switch.toml)')
    ap.add_argument('--out', required=False, help='output file (default: mgr_ab.toml next to the base)')
    ap.add_argument('--startup-bench', action='store_true',
                    help='also run the one-off CPU microbenchmark at the 180th game frame ([bench] log lines; no gameplay needed)')
    ap.add_argument('--light', action='store_true',
                    help='low-overhead A/B: info log with the [renut A/B] lines only; no CPU stack sampler, GPU timestamps, '
                         'memory report or per-draw diagnostics (use this for performance measurements)')
    ap.add_argument('--list-targets', action='store_true', help='print the targets and exit')
    args = ap.parse_args()

    if args.list_targets:
        for n, name in TARGETS.items():
            print(f'{n:2d}  {name}')
        return 0
    if args.target not in TARGETS:
        print(f'error: target {args.target} is not a supported A/B target; see --list-targets', file=sys.stderr)
        return 2
    if args.ab_seconds < 1 or args.stats_seconds < 1:
        print('error: --ab-seconds and --stats-seconds must be positive', file=sys.stderr)
        return 2
    if args.stats_seconds < 2 * args.ab_seconds:
        print(f'warning: --stats-seconds {args.stats_seconds} < 2 * --ab-seconds {args.ab_seconds}; '
              'the [renut A/B] lines will usually hold incomplete halves', file=sys.stderr)

    out = pathlib.Path(args.out) if args.out else (pathlib.Path(args.base).parent / 'mgr_ab.toml')
    text = pathlib.Path(args.base).read_text(encoding='utf-8')

    # --light: only info logging plus the in-run A/B; the performance-relevant work stays as in the normal config.
    if args.light:
        settings = [
            ('log_to_file', 'true'),
            ('log_level', '"info"'),
            ('log_async', 'false'),
            ('log_flush_interval', '5'),
            ('log_max_file_size_mb', '10'),
            ('log_max_files', '3'),
            ('switch_profile_report', 'false'),
            ('switch_profile_stacks', 'false'),
            ('sa2_enhancements_report_s', '0'),
            ('renut_memory_report', '0'),
            ('renut_gpu_profile', '0'),
            ('banjo_renut_diag_gpu_shaders', 'false'),
            ('sa2_renut_lean_diagnostics', 'true'),
            ('banjo_renut_diag_counts', 'false'),
            ('banjo_renut_diag_draw_log_s', '0'),
            ('banjo_renut_diag_stream_dump_vs', '""'),
            ('banjo_renut_stats_s', str(args.stats_seconds)),
            ('sa2_renut_pacing_report_s', '10'),
            ('banjo_renut_ab_target', str(args.target)),
            ('banjo_renut_ab_s', str(args.ab_seconds)),
        ]
    else:
        # Diagnostics: info logging to SD (flushed every 2 s), CPU stack sampler, reports, and the in-run A/B.
        settings = [
            ('log_to_file', 'true'),
            ('log_level', '"info"'),
            ('log_async', 'false'),
            ('log_flush_interval', '2'),
            ('log_max_file_size_mb', '40'),
            ('log_max_files', '5'),
            ('switch_profile_report', 'true'),
            ('switch_profile_stacks', 'true'),
            ('sa2_enhancements_report_s', '10'),
            ('renut_memory_report', '5'),
            ('renut_gpu_profile', '2'),
            ('banjo_renut_diag_gpu_shaders', 'true'),
            ('sa2_renut_lean_diagnostics', 'false'),
            ('banjo_renut_diag_counts', 'true'),
            ('banjo_renut_stats_s', str(args.stats_seconds)),
            ('sa2_renut_pacing_report_s', '1'),
            ('banjo_renut_ab_target', str(args.target)),
            ('banjo_renut_ab_s', str(args.ab_seconds)),
        ]
    if args.startup_bench:
        settings.append(('mgr_startup_bench', 'true'))
    for key, value in settings:
        text = set_key(text, key, value)
    for warning in validate_target(text, args.target):
        print(warning, file=sys.stderr)

    header = (
        '# In-run A/B diagnostic config. DO NOT keep this as the normal mgr.toml when done: it logs to\n'
        + ('# the SD card. Light mode: no CPU sampler or GPU timestamps; only the [renut A/B] lines. '
         'Restore mgr.toml.normal after the test.\n' if args.light else
         '# the SD card and the CPU sampler is active. Restore mgr.toml.normal after the test.\n')
        + f'# Target {args.target}: {TARGETS[args.target]}  (off/on every {args.ab_seconds} s; report every {args.stats_seconds} s)\n'
        + ('# mgr_startup_bench: a one-off CPU microbenchmark runs at the 180th frame and logs [bench] lines; no input needed.\n'
           if args.startup_bench else '')
        + '# Summarise the log with: python tools/mgr_ab_report.py <mgr_00N.log>\n'
    )
    out.write_text(header + text, encoding='utf-8', newline='\n')
    print(f'wrote {out} (target {args.target} = {TARGETS[args.target]}, half {args.ab_seconds} s, report {args.stats_seconds} s)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
