#!/usr/bin/env python3
"""Decode AMD CPM tables ($A26 topology, $A10/$A19 GPIO, $A15 reset) from the unpacked reset image."""
import struct, sys
d = open(sys.argv[1], 'rb').read()
def tables(sig):
    i = d.find(sig)
    while i >= 0:
        sz, r, plat = struct.unpack_from('<III', d, i + 4)
        if 0x10 < sz < 0x4000 and r == 0 and plat in (1, 0xf): yield i, sz
        i = d.find(sig, i + 1)
for h, sz in tables(b'$A26'):
    print(f'\n$A26 {h:#x} size {sz:#x}')
    base, stride = h + 0x18, 0x1a4
    for n in range((sz - 0x18) // stride + 1):
        o = base + n * stride
        if o + 20 > h + sz: break
        t, hp, a, b, grp, *_ = d[o:o+8]; dev, fn = d[o+8] >> 3, d[o+9] & 7  # byte 8 bit 0 = port present
        if not any(d[o:o+20]): continue
        print(f'  [{n:2}] type {t} hotplug {hp} lanes {a:3}-{b:3} group {grp:#04x} dev {dev}.{fn}  raw {d[o:o+24].hex(" ",4)}')
for sig in (b'$A10', b'$A19'):
    for h, sz in tables(sig):
        print(f'\n{sig.decode()} {h:#x}:', end='')
        k = 0
        for o in range(h + 16, h + sz, 4):
            pin, attr = struct.unpack_from('<HH', d, o)
            if pin & 0xff == 0xff: break
            print(('\n   ' if k % 6 == 0 else '') + f' {{{pin}, {attr:#06x}}},', end=''); k += 1
        print()
for h, sz in tables(b'$A15'):
    print(f'\n$A15 {h:#x}:'); 
    for o in range(h + 16, h + sz, 4):
        if d[o] == 0xff: break
        print('  ', d[o:o+4].hex(' '), end=';')
    print()
