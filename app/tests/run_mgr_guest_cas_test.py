#!/usr/bin/env python3
"""Tests for tools/guest_cas.py: replacing an older marked macro block in a generated PCH, and idempotence.

Runs entirely on the host with a synthetic generated tree; no game or compiler needed.
"""
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
TOOL = root / 'tools' / 'guest_cas.py'
MARKER = '// rexglue ports: guest compare-and-swap without the trailing barrier (tools/guest_cas.py)'
NEW_GUARD = '#if defined(__aarch64__) && !defined(REX_ATOMIC_NO_LEGACY_CHECK)'
OLD_GUARD = '#if defined(__aarch64__)'
ANCHOR = '#define REX_LOAD_U8(x)'


def run(gen, *extra):
    result = subprocess.run([sys.executable, str(TOOL), '--gen', str(gen), *extra],
                            capture_output=True, text=True, cwd=root)
    if result.returncode != 0:
        raise AssertionError(f'guest_cas.py exited {result.returncode}:\n{result.stderr or result.stdout}')
    return result.stdout


def main():
    with tempfile.TemporaryDirectory() as tmp:
        gen = Path(tmp)
        pch = gen / 'sa2_pch.h'
        cpp = gen / 'sa2_recomp.0.cpp'
        pch.write_text(ANCHOR + ' (x)\n', encoding='utf-8')
        cpp.write_text('int cas(void* p, int e, int d) { return __sync_bool_compare_and_swap(p, e, d); }\n',
                       encoding='utf-8')

        # A fresh PCH gets the current block and the CAS call is rewritten.
        run(gen)
        text = pch.read_text(encoding='utf-8')
        assert text.count(MARKER) == 1, text
        assert NEW_GUARD in text and ANCHOR in text, text
        assert 'REX_GUEST_CAS(' in cpp.read_text(encoding='utf-8')
        assert '__sync_bool_compare_and_swap' not in cpp.read_text(encoding='utf-8')

        # An existing block from an older generated PCH (without the REX_ATOMIC_NO_LEGACY_CHECK guard) is stale.
        # Put another post-codegen macro block after ours (as the real generated PCH does): refreshing ours must keep it.
        other = '#define REX_OTHER_BLOCK 1\n'
        text = text.replace(ANCHOR, other + ANCHOR, 1)
        pch.write_text(text, encoding='utf-8')
        stale = text.replace(NEW_GUARD, OLD_GUARD)
        assert stale != text and stale.count(MARKER) == 1
        pch.write_text(stale, encoding='utf-8')
        out = run(gen, '--check')
        assert 'needs the current macro block' in out, out
        assert pch.read_text(encoding='utf-8') == stale, '--check must not modify the PCH'

        # The next run replaces the stale block, and running again leaves the tree unchanged.
        out = run(gen)
        assert 'updated' in out, out
        refreshed = pch.read_text(encoding='utf-8')
        assert refreshed.count(MARKER) == 1 and NEW_GUARD in refreshed, refreshed
        assert OLD_GUARD + '\n' not in refreshed, refreshed
        assert other in refreshed and ANCHOR in refreshed, refreshed
        assert refreshed.index(MARKER) < refreshed.index(ANCHOR), refreshed
        before = hashlib.sha256(refreshed.encode()).hexdigest()
        out = run(gen)
        assert 'updated' not in out, out
        assert hashlib.sha256(pch.read_text(encoding='utf-8').encode()).hexdigest() == before

    print('PASS guest_cas: fresh block, stale block refresh preserving later blocks, --check, idempotent rerun')
    return 0


if __name__ == '__main__':
    sys.exit(main())
