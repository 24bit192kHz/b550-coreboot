#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Does anything in the stock boot image keep a checksum over the bytes the switch changes?
Walks every firmware volume and file (FFS) in the unpacked image, stock and with the switch."""
import struct, sys, pathlib
P = pathlib.Path(__file__).resolve().parent.parent
a = (P/'re/reset-image-0x62.bin').read_bytes(); b = (P/'out/switch-image.bin').read_bytes()
diff = [i for i in range(len(a)) if a[i] != b[i]]; print(f'{len(diff)} bytes differ, {diff[0]:#x}-{diff[-1]:#x} of {len(a):#x}')
bad = 0
def files(img, fv):
    ln, _, _, hl, ck, eh = struct.unpack_from('<Q4sIHHH', img, fv + 32); p = fv + hl
    if eh: p = fv + eh + struct.unpack_from('<I', img, fv + eh + 16)[0]
    p = (p - fv + 7 & ~7) + fv
    while p + 24 <= fv + ln:
        h = img[p:p + 24]
        if h == b'\xff' * 24: break
        sz = int.from_bytes(h[20:23], 'little'); big = h[19] & 1; hs = 32 if big else 24
        if big: sz = struct.unpack_from('<Q', img, p + 24)[0]
        if sz < hs or p + sz > fv + ln: print(f'    broken file at {p:#x}'); break
        head = (sum(img[p:p + hs]) - h[17] - h[23]) & 0xff
        want = (-sum(img[p + hs:p + sz])) & 0xff if h[19] & 0x40 else 0xaa
        yield p, sz, h[:16].hex(), h[18], h[19], head == 0, h[17] == want
        p = (p + sz - fv + 7 & ~7) + fv
p = a.find(b'_FVH')
while p >= 0:
    fv = p - 40; ln = struct.unpack_from('<Q', a, fv + 32)[0]
    if ln <= len(a) - fv:
        hit = [d for d in diff if fv <= d < fv + ln]; fa = list(files(a, fv)); fb = list(files(b, fv))
        print(f'volume {fv:#x}-{fv + ln:#x}: {len(fa)} files, {len(hit)} changed bytes, last file ends at {max((x[0] + x[1] for x in fa), default=fv):#x}')
        for x, y in zip(fa, fb):
            h = [d for d in hit if x[0] <= d < x[0] + x[1]]
            if h: print(f'    file {x[2]} type {x[3]:#x} at {x[0]:#x}+{x[1]:#x} attributes {x[4]:#x} (data checksum {"kept" if x[4] & 0x40 else "not kept"}) holds {len(h)} changed bytes at {h[0]:#x}..: checksum ok before {x[6]}, after {y[6]}')
            if x[6] and not y[6] or x[5] and not y[5]: bad = 1
    p = a.find(b'_FVH', p + 1)
print('A FILE CHECKSUM IS BROKEN BY THE SWITCH' if bad else 'no file checksum is changed by the switch'); sys.exit(bad)
