#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""regions.py a.rom b.rom: list the 4 KiB-aligned ranges that differ, with byte counts"""
import sys
a, b = (open(p, 'rb').read() for p in sys.argv[1:3]); print(len(a), len(b)); S = 4096
bad = [o for o in range(0, min(len(a), len(b)), S) if a[o:o+S] != b[o:o+S]]; r = []
for o in bad:
    if r and r[-1][1] == o: r[-1][1] = o + S
    else: r.append([o, o + S])
for s, e in r:
    n = sum(x != y for x, y in zip(a[s:e], b[s:e])); f = all(x == 0xff for x in b[s:e]) and 'second file blank'
    print(f'{s:#09x}-{e:#09x} {(e-s)//1024:6} KiB, {n} bytes differ {f or ""}')
