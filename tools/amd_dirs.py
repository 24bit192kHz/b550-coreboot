#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""List the AMD EFS / PSP / BIOS directories of an AM4 image of 16 or 32 MiB, per 16 MiB bank. The file must start with the flash content."""
import struct, sys
rom = open(sys.argv[1], 'rb').read()
BANK = 1 << 24
def u32(o): return struct.unpack_from('<I', rom, o)[0]
def off(ptr, b):
    if ptr in (0, 0xffffffff): return None
    return b + (ptr & (BANK - 1))
def fletcher(d):
    a = c = 0xffff
    for (w,) in struct.iter_unpack('<H', d): a = (a + w) % 65535; c = (c + a) % 65535
    return (c or 65535) << 16 | (a or 65535)
seen = set()
def show(o, b, ind=0):
    if o is None or o in seen or o + 16 > len(rom): return
    seen.add(o); c = rom[o:o+4]; p = '  ' * ind
    if c in (b'2PSP', b'2BHD'):
        n = u32(o + 8); print(f'{p}{o:#09x} {c.decode()} combo, {n} entries')
        for i in range(n):
            sel, pid, q = struct.unpack_from('<IIQ', rom, o + 32 + i * 16)
            print(f'{p}  id {pid:#010x}:'); show(off(q, b), b, ind + 2)
    elif c in (b'$PSP', b'$PL2', b'$BHD', b'$BL2'):
        n = u32(o + 8); es = 16 if c[1:2] == b'P' else 24
        ok = fletcher(rom[o+8:o+16+n*es]) == u32(o + 4)
        print(f'{p}{o:#09x} {c.decode()} {n} entries, checksum {"ok" if ok else "BAD"}')
        subs = []
        for i in range(n):
            e = o + 16 + i * es; t, sub = rom[e], rom[e+3] & 7 if es == 24 else rom[e+1]; sz, src = struct.unpack_from('<IQ', rom, e + 4)
            x = ''
            if es == 24: x = f' flags {rom[e+2]:#04x} inst {rom[e+2]>>4} dst {struct.unpack_from("<Q", rom, e+16)[0]:#x}'
            if t in (0x40, 0x70, 0x48, 0x4a): subs.append(off(src, b))
            print(f'{p}  {t:#04x}.{sub:x} size {sz:#8x} src {src:#x}{x}')
        for s in subs: show(s, b, ind + 1)
    else: print(f'{p}{o:#09x} no directory ({c!r})')
for b in (0, BANK):
    e = b + 0x20000
    if e + 0x50 > len(rom) or u32(e) != 0x55aa55aa: continue
    print(f'=== EFS {e:#x}'); print('  ' + ' '.join(f'{i*4:02x}:{u32(e+i*4):08x}' for i in range(20)))
    for f in (0x10, 0x14, 0x18, 0x1c, 0x20, 0x24, 0x28):
        o = off(u32(e + f), b)
        if o: print(f' EFS+{f:#x}'); show(o, b, 1)
