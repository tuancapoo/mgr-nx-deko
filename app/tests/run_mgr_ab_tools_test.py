#!/usr/bin/env python3
"""Tests for tools/mgr_ab_config.py and tools/mgr_ab_report.py (the in-run A/B harness).

Runs entirely on the host with synthetic logs; no game, console or compiler needed.
"""
import subprocess
import sys
import tempfile
import re
from pathlib import Path

root = Path(__file__).resolve().parents[2]


def run_py(script, *args, stderr_has=(), stderr_lacks=()):
    result = subprocess.run([sys.executable, str(root / 'tools' / script), *args],
                            capture_output=True, text=True, cwd=root)
    if result.returncode != 0:
        raise AssertionError(f'{script} exited {result.returncode}:\n{result.stderr or result.stdout}')
    for text in stderr_has:
        assert text in result.stderr, f'{script}: expected {text!r} in stderr:\n{result.stderr}'
    for text in stderr_lacks:
        assert text not in result.stderr, f'{script}: unexpected {text!r} in stderr:\n{result.stderr}'
    return result.stdout


def test_config_generator():
    out = run_py('mgr_ab_config.py', '--list-targets')
    assert '20  banjo_renut_exact_sample' in out, out
    assert '19  banjo_deko3d_auto_kick_draws' in out, out

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'mgr.toml'
        msg = run_py('mgr_ab_config.py', '--target', '20', '--ab-seconds', '5', '--stats-seconds', '10',
                     '--light', '--out', str(path), stderr_lacks=['warning:'])
        assert 'banjo_renut_exact_sample' in msg, msg
        text = path.read_text(encoding='utf-8')
        expected = {
            'banjo_renut_ab_target': '20',
            'banjo_renut_ab_s': '5',
            'banjo_renut_stats_s': '10',
            'log_to_file': 'true',
            'log_level': '"info"',
            'switch_profile_report': 'false',
            'switch_profile_stacks': 'false',
            'renut_gpu_profile': '0',
            'sa2_renut_lean_diagnostics': 'true',
            'banjo_renut_diag_counts': 'false',
            'banjo_renut_diag_draw_log_s': '0',
            'banjo_renut_diag_stream_dump_vs': '""',
            'banjo_renut_exact_sample': 'true',
            'banjo_background_compile_core': '0',
            'banjo_deko3d_auto_kick_draws': '0',
        }
        for key, value in expected.items():
            line = f'{key} = {value}'
            assert line in text.splitlines(), f'light A/B config lacks {line!r}'

        bench = Path(tmp) / 'bench.toml'
        run_py('mgr_ab_config.py', '--target', '0', '--startup-bench', '--light', '--out', str(bench))
        assert 'mgr_startup_bench = true' in bench.read_text(encoding='utf-8')

        # A target whose feature is disabled by the base compares identical states: warn, do not invent a value.
        run_py('mgr_ab_config.py', '--target', '19', '--out', str(Path(tmp) / 'kick_shipped.toml'),
               stderr_has=['banjo_deko3d_auto_kick_draws', 'inactive in its on half'])
        base_off = Path(tmp) / 'off_sample.toml'
        base_off.write_text('banjo_renut_exact_sample = false\nbanjo_renut_exact_streams = true\n', encoding='utf-8')
        run_py('mgr_ab_config.py', '--target', '20', '--base', str(base_off), '--out', str(Path(tmp) / 'off_out.toml'),
               stderr_has=['banjo_renut_exact_sample', 'inactive in its on half'])
        base_kick = Path(tmp) / 'kick.toml'
        base_kick.write_text('banjo_deko3d_auto_kick_draws = 300\nbanjo_deko3d_eager_kicks = true\n', encoding='utf-8')
        run_py('mgr_ab_config.py', '--target', '19', '--base', str(base_kick), '--out', str(Path(tmp) / 'kick_out.toml'),
               stderr_lacks=['warning:'])

        # Indented keys in a custom base are replaced, not duplicated, and log_level is not appended twice.
        base_indented = Path(tmp) / 'indented.toml'
        base_indented.write_text('  log_level = "warn"\n  log_to_file = false\nbanjo_renut_exact_sample = true\n',
                                 encoding='utf-8')
        indented = Path(tmp) / 'indented_out.toml'
        run_py('mgr_ab_config.py', '--target', '20', '--light', '--base', str(base_indented), '--out', str(indented),
               stderr_lacks=['warning:'])
        lines = [line for line in indented.read_text(encoding='utf-8').splitlines()
                 if re.match(r'^[ \t]*log_level[ \t]*=', line)]
        assert lines == ['log_level = "info"'], lines


SYNTHETIC_LOG = """\
[2026-12-27 01:20:30.000] [info] [core] [t1] [renut A/B] banjo_deko3d_auto_kick_draws (target 19): on 32.10 fps, render thread 18.50 ms a frame, GPU 21.30 ms a frame (5 s); off 25.40 fps, render thread 22.10 ms a frame, GPU 27.00 ms a frame (5 s)
[2026-12-27 01:20:40.000] [info] [core] [t1] [renut A/B] banjo_deko3d_auto_kick_draws (target 19): on 30.20 fps, render thread 17.80 ms a frame, GPU 22.80 ms a frame (5 s); off 24.80 fps, render thread 22.60 ms a frame, GPU 28.20 ms a frame (5 s)
[2026-12-27 01:20:50.000] [info] [core] [t1] [renut A/B] banjo_deko3d_auto_kick_draws (target 19): on 29.00 fps, render thread 18.00 ms a frame, GPU 23.00 ms a frame (2 s); off 0.00 fps, render thread 0.00 ms a frame, GPU 0.00 ms a frame (0 s)
[2026-12-27 01:20:31.000] [info] [core] [t1] [renut] 1.0 s: 30 game frames (30.00 fps), max frame 40.0 ms (30 over 20 ms, 30 over 33 ms, 0 over 50 ms), render thread busy 18.00 ms a frame (30 frames), GPU 22.00 ms a frame (30 frames); 30000 draws, SharedConstants reused by 0 (banjo_renut_shared_dedupe); cached streams: 0 checks of 0.0 MB
[2026-12-27 01:20:32.000] [info] [core] [t1] [renut] 1.0 s: 20 game frames (20.00 fps), max frame 55.0 ms (20 over 20 ms, 20 over 33 ms, 3 over 50 ms), render thread busy 25.00 ms a frame (19 frames), GPU 27.00 ms a frame (21 frames); 40000 draws, SharedConstants reused by 0 (banjo_renut_shared_dedupe); cached streams: 0 checks of 0.0 MB
[2026-12-27 01:20:33.000] [info] [core] [t1] [renut] 1.0 s: 60 game frames (60.00 fps), max frame 17.0 ms (0 over 20 ms, 0 over 33 ms, 0 over 50 ms), render thread busy 0.50 ms a frame (60 frames), GPU 6.00 ms a frame (60 frames); 360 draws, SharedConstants reused by 0 (banjo_renut_shared_dedupe); cached streams: 0 checks of 0.0 MB
[2026-12-27 01:20:34.000] [info] [core] [t1] [bench] content hash 65536 B x 1024: 25.00 ms total, 24414 ns/call, 2560 MB/s
"""


def test_report():
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / 'mgr_999.log'
        log.write_text(SYNTHETIC_LOG, encoding='utf-8')

        out = run_py('mgr_ab_report.py', str(log))
        assert '2 full window(s), 1 partial skipped' in out, out
        assert 'TOTAL on :  31.15 fps' in out, out
        assert 'TOTAL off:  25.10 fps' in out, out
        assert 'on vs off:  +6.05 fps (+24.1%)' in out, out
        assert 'render -4.19 ms' in out and 'GPU -5.57 ms' in out, out

        out = run_py('mgr_ab_report.py', '--compare', str(log))
        assert 'heavy interval(s) with >= 300' in out, out
        assert '25.00 fps, render 20.71 ms, GPU 24.06 ms, 1400 draws/frame' in out, out

        out = run_py('mgr_ab_report.py', '--bench', str(log))
        assert 'content hash 65536 B x 1024' in out, out


def main():
    test_config_generator()
    test_report()
    print('PASS mgr A/B tools: config generator (targets, light mode, diag-count switch, target checks, indented keys, '
          'startup bench) and report (A/B, --compare weighted by render/GPU counts, --bench)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
