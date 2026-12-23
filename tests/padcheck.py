#!/usr/bin/env python3
"""Final pad state the port programs, compared with the live board (baseline/gpio.txt, IOMUX)."""
import re, pathlib, sys
P = pathlib.Path(__file__).resolve().parent.parent
src = (P/'src/cb-ms7c02/src/mainboard/gigabyte/b550_aorus_elite_v2/dxio.c').read_text()
pads = [(int(a), int(b, 16)) for a, b in re.findall(r'\{ (\d+), (0x[0-9a-f]+) \}', src)]
resets = {int(b): int(a) for a, b in re.findall(r'\.group = (\d+), \.pin = (\d+)', src)}
live = {int(a): int(b, 16) for a, b in re.findall(r'^#(\d+)\s.*\|(0x[0-9a-f]+)\s*$', (P/'baseline/gpio.txt').read_text(), re.M)}
mux = {3:0, 5:0, 8:0, 9:0, 17:0, 23:0, 26:0, 76:0, 84:0, 85:1, 90:2, 91:0, 92:0, 115:0, 116:1,
       130:1, 131:0, 132:0, 135:2, 136:1, 137:2, 138:1, 140:2, 141:1, 142:2, 143:1}
bad = 0
for pin, attr in pads + [(26, None)]:
    l = live[pin] >> 16 & 0xff
    v, m = l, mux.get(pin)
    if attr is None:
        want, wm = 0xc0, 0                       # shared PCIE_RST_L, released, mux back to native
        note = 'PCIE_RST'
    else:
        if attr & 0x80:
            v = (v & 0xc7) | (8 if attr & 4 else 0) | (0x10 if attr & 0x20 else 0) | (0x20 if attr & 0x40 else 0)
        if not attr & 8:
            v = v & 0x7f if attr & 2 else (v | 0xc0 if attr & 1 else (v & 0xbf) | 0x80)
        if pin in resets: v |= 0xc0              # after the group is released
        want, wm = v & 0xf8, attr >> 8 & 7
        note = f'reset group {resets[pin]}' if pin in resets else ''
    mask = 0xb8 if not (want & 0x80) else 0xf8    # output value only matters for outputs
    ok = (l & mask) == (want & mask) and (m is None or m == wm)
    bad += not ok
    print(f"{'ok  ' if ok else 'DIFF'} GPIO{pin:<4} live ctl {l:02x} mux {m}  port ctl {want:02x} mux {wm} {note}")
print('all pads match' if not bad else f'{bad} differ'); sys.exit(bool(bad))
