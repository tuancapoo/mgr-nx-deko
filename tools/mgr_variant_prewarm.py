#!/usr/bin/env python3
"""Prewarm MGR's deko3d specialization variants for the warm DKSH cache.

The shipped config keeps the same pixel/vertex shaders for every draw, but the renderer still
specializes a few constants per pipeline:

  903 = 8   the alpha test is disabled (Always): the compare and discard compile away, so a
            depth-writing opaque draw keeps the GPU's early depth test.
  909 = 1   the draw writes neither depth nor stencil: depth/stencil test before the shader
            (the earlyz pass adds layout(early_fragment_tests)).
  904 = 1   a vertex shader with tessellation code is used by a non-tessellated draw.
  905 = m   the vertex shader only writes the outputs its pixel shader reads.
  906 = m   pixel-shader inputs the paired vertex shader writes as zero.

Without these entries, the first hit with each particle/effect shader compiles a uam variant on
the render thread (visible as a hitch).

This tool enumerates those variants from the optimized GLSL without a pipeline list:
  - every pixel-shader early-Z / alpha-off variant;
  - every vertex-shader tessellation (904) variant;
  - output-trim (905) values for the most common pixel-shader input masks (see --top-masks);
  - input-zero (906) variants from the translator's // banjo-vszero masks.
The variant text and FNV-1a key are built exactly as plume's Deko3DDevice::loadVariant does:
defines sorted by id, inserted after the first line of the shader.

Usage:
  python tools/mgr_variant_prewarm.py --glsl out/mgr-deko-shaders/conversion/glsl_opt \
      --cache app/out/renut_switch/deko3d_shaders.bin --top-masks 12 --jobs 10
"""
import argparse
import os
import re
import struct
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import deko3d_variant_cache as dvc  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UAM = os.path.join(ROOT, 'out', 'deko3d_tools', 'uam-build', 'uam.exe')
LOC_IN_RE = re.compile(r'^layout\(location = (\d+)\) in ', re.M)
LOC_OUT_RE = re.compile(r'^layout\(location = (\d+)\) out ', re.M)
VSZERO_RE = re.compile(r'^// banjo-vszero=0x([0-9a-fA-F]+)$', re.M)
TAG = dvc.TAG


def location_mask(text, regex):
    mask = 0
    for m in regex.finditer(text):
        loc = int(m.group(1))
        if loc < 32:
            mask |= 1 << loc
    return mask


def vs_zero_masks(texts):
    masks = set()
    for text in texts.values():
        m = VSZERO_RE.search(text)
        if m:
            masks.add(int(m.group(1), 16))
    return sorted(masks)


def _combos(options):
    out = [{}]
    for d in options:
        out += [{**s, **d} for s in list(out)]
    return out


def collect_variants(glsl_dir, top_masks=16):
    """Return {fnv1a64: (uam stage, variant GLSL text)} for the specialization set."""
    texts = {}
    for name in sorted(os.listdir(glsl_dir)):
        if name.endswith('.glsl') and name[:3] in ('vs_', 'ps_'):
            with open(os.path.join(glsl_dir, name), encoding='utf-8') as f:
                texts[name] = f.read()

    ps_masks = {}
    for name, text in texts.items():
        if name.startswith('ps_'):
            ps_masks[text] = location_mask(text, LOC_IN_RE)
    from collections import Counter
    mask_rank = [m for m, _ in Counter(ps_masks.values()).most_common(top_masks)]
    zero_masks = vs_zero_masks(texts)
    items = {}

    def add(text, stage, spec):
        defaults = dvc.spec_defaults(text)
        defines = dvc.variant_defines(defaults, spec)
        if not defines:
            return
        vt = dvc.variant_text(text, defines)
        key = dvc.fnv1a64(vt.encode('utf-8'))
        items.setdefault(key, (stage, vt))

    # Pixel shaders: early-Z and alpha-off variants, alone and together, with the input-zero mask.
    for name, text in texts.items():
        if not name.startswith('ps_'):
            continue
        has = lambda cid: f'SPIRV_CROSS_CONSTANT_ID_{cid}' in text
        opts = []
        if has(903):
            opts.append({903: 8})
        if has(909):
            opts.append({909: 1})
        base = _combos(opts)
        for spec in base:
            add(text, 'frag', spec)
        if has(906):
            ins = ps_masks[text]
            zs = sorted({z & ins for z in zero_masks if (z & ins)})
            for z in zs:
                for spec in base:
                    add(text, 'frag', {**spec, 906: z})

    # Vertex shaders: tessellation (904) and output trim (905) variants, alone and together.
    for name, text in texts.items():
        if not name.startswith('vs_'):
            continue
        has904 = 'SPIRV_CROSS_CONSTANT_ID_904' in text
        has905 = 'SPIRV_CROSS_CONSTANT_ID_905' in text
        specs = []
        if has904:
            specs.append({904: 1})
        if has905:
            outs = location_mask(text, LOC_OUT_RE)
            for mask in mask_rank + [0]:
                v = mask & outs
                if v == outs:
                    continue
                specs.append({905: v})
                if has904:
                    specs.append({904: 1, 905: v})
        seen = set()
        for spec in specs:
            key_spec = tuple(sorted(spec.items()))
            if key_spec in seen:
                continue
            seen.add(key_spec)
            add(text, 'vert', spec)
    return items


def compile_variants(items, uam=UAM, jobs=8):
    """Compile {(key:(stage,text))} to {key: dksh bytes}."""
    entries = [(key, stage, text) for key, (stage, text) in sorted(items.items())]
    result = {}
    failed = []
    with ThreadPoolExecutor(jobs) as pool:
        for key, dksh, err in pool.map(lambda it: _compile_one(it, uam), entries, chunksize=8):
            if dksh is None:
                failed.append((key, err))
            else:
                result[key] = dksh
    return result, failed


def _compile_one(item, uam):
    """Like deko3d_variant_cache.compile_one, with an overridable uam path."""
    key, stage, text = item
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'v.glsl')
        out = os.path.join(tmp, 'v.dksh')
        with open(src, 'wb') as f:
            f.write(text.encode('utf-8'))
        r = subprocess.run([uam, '-s', stage, '-o', out, src], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.isfile(out):
            return key, None, (r.stdout + r.stderr).strip()[:300]
        with open(out, 'rb') as f:
            return key, f.read(), ''


def read_cache_dict(path):
    if not os.path.isfile(path):
        return {}
    data = open(path, 'rb').read()
    if data[:4] != b'BDKC' or data[8:24] != TAG:
        raise SystemExit(f'{path}: not a current DKSH cache (BDKC / {TAG!r})')
    out = {}
    at = 24
    while at + 16 <= len(data):
        key, size = struct.unpack_from('<QI', data, at)
        if size < 64 or at + 12 + size > len(data) or data[at + 12:at + 16] != b'DKSH':
            break
        out[key] = data[at + 12:at + 12 + size]
        at += 12 + size
    return out


def write_cache_dict(path, entries):
    data = bytearray(b'BDKC' + struct.pack('<I', 1) + TAG)
    for key, dksh in sorted(entries.items()):
        data += struct.pack('<QI', key, len(dksh)) + dksh
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--glsl', default=os.path.join(ROOT, 'out', 'mgr-deko-shaders', 'conversion', 'glsl_opt'))
    ap.add_argument('--uam', default=UAM)
    ap.add_argument('--cache', default=os.path.join(ROOT, 'app', 'out', 'renut_switch', 'deko3d_shaders.bin'),
                    help='existing BDKC cache to merge the variants into')
    ap.add_argument('--out', default='', help='write to this cache path instead of merging into --cache')
    ap.add_argument('--top-masks', type=int, default=16,
                    help='pixel-shader input masks (most common first) used for output-trim variants')
    ap.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 4) - 2))
    a = ap.parse_args()
    items = collect_variants(a.glsl, a.top_masks)
    print(f'mgr_variant_prewarm: {len(items)} variants to compile', flush=True)
    compiled, failed = compile_variants(items, a.uam, a.jobs)
    if failed:
        for key, err in failed[:10]:
            print(f'  failed {key:016X}: {err}')
        print(f'  {len(failed)} of {len(items)} variants failed to compile')
    existing = read_cache_dict(a.cache)
    before = len(existing)
    existing.update(compiled)
    dest = a.out or a.cache
    write_cache_dict(dest, existing)
    print(f'mgr_variant_prewarm: {len(compiled)} compiled, {before} -> {len(existing)} entries -> {dest}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
