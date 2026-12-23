#!/usr/bin/env python3
"""Judge the four emulated probe boots of emu/probe.sh."""
import pathlib, re, sys
R = pathlib.Path(sys.argv[1]); bad = []
for n in (1, 2, 3, 4):
    o = (R / f'boot{n}.out').read_text(); c = (R / f'cmos{n}').read_bytes()
    reset = re.search(r'cf9 = 0xe after ([0-9.]+) s virtual, CF9 decode bit 1', o)
    line = f'boot {n}: ee={c[0xee]:02x} ef={c[0xef]:02x} f0={c[0xf0]:02x} f1={c[0xf1]:02x}  '
    if 'flash: 0 program commands' not in o or 'changed 4 KiB blocks: none' not in o:
        bad.append(f'boot {n} wrote to the flash')
    if n < 4:
        line += f'reset after {reset[1]} s' if reset else 'NO RESET'
        if not reset or (c[0xee], c[0xef], c[0xf0]) != (n, 255 - n, 0x10): bad.append(f'boot {n}')
    else:
        halted = re.search(r'CPU halted at .* last POST 0xc3', o)
        line += 'stays on at POST c3' if halted and not reset else 'DID NOT STOP'
        if not halted or reset or (c[0xee], c[0xef], c[0xf0], c[0xf1]) != (0, 0, 0x10, 0xd3): bad.append('boot 4')
    print(line)
print('PROBE PASS: three resets, then steady, no flash write' if not bad else f'PROBE FAIL: {bad}')
sys.exit(1 if bad else 0)
