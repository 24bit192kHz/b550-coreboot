#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""apcb.py rom...: list APCB entry 0x60 types and v3 tokens; with two ROMs, show token differences"""
import struct, sys
OFF = 0x16d6000
def parse(rom):
    d = rom[OFF:OFF+0x1000]; assert d[:4] == b'APCB'
    hs, ver, size, uid, cks = struct.unpack_from('<HHIIB', d, 4); out = {}; o = hs
    ok = sum(d[:size]) & 0xff == 0
    while o < size:
        sig, gid, ghs, gv, _, gs = struct.unpack_from('<4sHHHHI', d, o); p = o + ghs
        while p < o + gs:
            g, t, ts, inst, ct, cf, pm, us, ks, ko, bm = struct.unpack_from('<HHHHBBBBBBH', d, p)
            body = d[p+16:p+ts]
            if g == 0x3000:
                for i in range(0, len(body) - 7, 8):
                    k, v = struct.unpack_from('<II', body, i); out[('token', t, pm, bm, k)] = v
            else: out[('type', sig.decode(), g, t, inst, pm, bm)] = body
            p += (ts + 3) & ~3
        o += gs
    return size, ok, out
R = [parse(open(p, 'rb').read()) for p in sys.argv[1:]]
for p, (s, ok, t) in zip(sys.argv[1:], R): print(f'{p}: size {s:#x} checksum {"ok" if ok else "BAD"} {len(t)} items')
if len(R) == 2:
    a, b = R[0][2], R[1][2]
    for k in sorted(set(a) | set(b), key=str):
        if a.get(k) != b.get(k):
            f = lambda v: None if v is None else hex(v) if isinstance(v, int) else v.hex(' ', 4)[:150]
            kk = f'token {k[4]:#010x} (type {k[1]}, prio {k[2]:#x})' if k[0] == 'token' else f'{k[1]} group {k[2]:#x} type {k[3]:#x} inst {k[4]} prio {k[5]:#x}'
            print(' ', kk, '\n     live  ', f(a.get(k)), '\n     stock ', f(b.get(k)))
