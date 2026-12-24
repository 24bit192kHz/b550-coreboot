#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Would Gigabyte's Q-Flash still work on a chip with this image?

Repeats what F20c's QFlashHandler does before it offers an update (FUN_0000168c): it walks both
16 MiB halves of the chip in 4 KiB steps, takes every firmware volume with a valid header sum and
needs the board ID ($FID) and the board data ($BDR) in each half. Both halves must give the same
answers as the official chip content, otherwise the way back through the stock setup is gone.

Use: qflash_check.py IMAGE [OFFICIAL]"""
import pathlib, struct, sys, uuid

TOP = pathlib.Path(__file__).resolve().parent.parent
WANTED = {'$FID': '3fd1d3a2-99f7-420b-bc69-8bb1d492a332', '$BDR': '56e14f88-234b-4c34-b204-299670447247',
          'third': 'fd44820b-f1ab-41c0-ae4e-0c55556eb9bd'}

def volumes(half):
    for a in range(0, len(half), 0x1000):
        if half[a+0x28:a+0x2c] != b'_FVH': continue
        n = struct.unpack_from('<H', half, a + 0x30)[0]
        if n % 2 == 0 and a + n <= len(half) and sum(struct.unpack_from(f'<{n//2}H', half, a)) & 0xffff == 0: yield a, n

def files(half, a, n):
    size = struct.unpack_from('<Q', half, a + 0x20)[0]
    p, end = a + n, min(a + size, len(half))
    while p + 24 <= end:
        l = int.from_bytes(half[p+0x14:p+0x17], 'little')
        if l < 24 or l == 0xffffff: return
        yield str(uuid.UUID(bytes_le=half[p:p+16])), p, l
        p = (p - a + l + 7 & ~7) + a

def scan(rom):
    out = []
    for h in (0, 0x1000000):
        half, got = rom[h:h+0x1000000], {}
        for a, n in volumes(half):
            for g, p, l in files(half, a, n):
                for name, w in WANTED.items():
                    if g == w: got[name] = (hex(h + p), half[p:p+l])    # the last one found counts
        out.append(got)
    return out

def main():
    img = pathlib.Path(sys.argv[1]).read_bytes()
    ref = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else TOP / 'dumps/factory-F20c-live.rom').read_bytes()
    bad = 0
    for i, (a, b) in enumerate(zip(scan(img), scan(ref))):
        for name in WANTED:
            x, y = a.get(name), b.get(name)
            ok = x == y and (y is not None or name == 'third')
            bad += not ok
            print('ok  ' if ok else 'FAIL', ('lower', 'upper')[i], name, x[0] if x else 'not there', '' if ok else f'(official: {y[0] if y else None})')
    print('Q-Flash finds what it needs' if not bad else 'Q-FLASH WOULD REFUSE TO WORK')
    return bool(bad)

if __name__ == '__main__':
    if len(sys.argv) < 2: sys.exit(__doc__)
    sys.exit(main())
