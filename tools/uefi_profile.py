#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Name the UEFI drivers in a profile written by emu.py --profile: finds every loaded driver in the
saved memory by its code bytes and prints who waited, second by second.  uefi_profile.py PROFILE"""
import collections, pathlib, pickle, struct, sys
root = pathlib.Path(__file__).resolve().parent.parent
prof, mem = pickle.load(open(sys.argv[1], 'rb')); base = 0x800000
mods = []
for f in root.glob('build/edk2-ws/Build/UefiPayloadPkg*/RELEASE_*/X64/*.efi'):
    d = f.read_bytes(); pe = struct.unpack_from('<I', d, 0x3c)[0]
    if d[pe:pe+4] != b'PE\0\0': continue
    size = struct.unpack_from('<I', d, pe + 0x50)[0]; ep = struct.unpack_from('<I', d, pe + 0x28)[0]
    i = mem.find(d[ep:ep+0x60])
    while i >= 0: mods.append((base + i - ep, size, f.stem)); i = mem.find(d[ep:ep+0x60], i + 1)
def name(a):
    for b, s, n in mods:
        if b <= a < b + s: return f'{n}+{a-b:#x}'
    return hex(a)
c = collections.OrderedDict()
for t, st in prof:
    k = (int(t / 2e6) * 2, ' < '.join(dict.fromkeys(name(a).split('+')[0] for a in st)))
    c[k] = c.get(k, 0) + 1
for (t, k), n in c.items():
    if n > 20: print(f'{t:4} s {n:6} {k}')
