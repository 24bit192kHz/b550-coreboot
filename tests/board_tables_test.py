#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""tools/board_tables.py must find the same links in Gigabyte's BIOS as the port uses in ports.c."""
import pathlib, re, subprocess, sys
P = pathlib.Path(__file__).resolve().parent.parent
def ports(text):
    return [re.findall(r'\.(\w+) = ([^,\n]+),', b) for b in re.findall(r'\{([^{}]*\.first_lane[^{}]*)\}', re.sub(r'/\*.*?\*/', '', text, flags=re.S))]
bios = subprocess.run([sys.executable, '-I', P/'tools/board_tables.py', P/'official/B550AORUSELITEV2.F20c', '--c'], capture_output=True, text=True).stdout
ours = (P/'src/coreboot/src/mainboard/gigabyte/b550_aorus_elite_v2/ports.c').read_text()
a, b = ports(bios), ports(ours)
print(f'{len(a)} links in the vendor BIOS, {len(b)} in ports.c: ' + ('the same' if a == b and a else f'DIFFERENT\n{a}\n{b}')); sys.exit(a != b or not a)
