#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Join Gigabyte's lower half of the flash with a complete coreboot.rom, and check the AMD directories in it.

  make_full.py GIGABYTE_BIOS COREBOOT_ROM OUT

The lower half is for processors that this port does not support. It stays as Gigabyte ships it."""
import hashlib, struct, sys
BANK = 1 << 24
vendor, rom, out = (sys.argv[1:4]); v, c = open(vendor, 'rb').read(), open(rom, 'rb').read()
def need(ok, msg):
    if not ok: sys.exit('FAIL: ' + msg)
    print('ok   ' + msg)
def u32(o): return struct.unpack_from('<I', c, o)[0]
def fletcher32(b):
    a = s = 0xffff
    for (w,) in struct.iter_unpack('<H', b): a = (a + w) % 65535; s = (s + a) % 65535
    return (s or 65535) << 16 | (a or 65535)
def directory(o, name, step):
    n = u32(o + 8)
    need(c[o:o + 4] == name and 0 < n < 64 and fletcher32(c[o + 8:o + 16 + n * step]) == u32(o + 4), f'{name.decode()} at {o:#x}: {n} entries, checksum')
    return {c[e]: struct.unpack_from('<IQ', c, e + 4) for e in range(o + 16, o + 16 + n * step, step)}
need(len(v) == 2 * BANK and len(c) == BANK, 'sizes: 32 MiB from Gigabyte, 16 MiB coreboot')
need(u32(0x20000) == 0x55aa55aa, 'Embedded Firmware Structure at 0x20000')
combo = u32(0x20014) & BANK - 1
psp = u32(combo + 40) & BANK - 1 if c[combo:combo + 4] == b'2PSP' else combo
one = directory(psp, b'$PSP', 16); two = directory(one[0x40][1] & BANK - 1, b'$PL2', 16)
need(1 in one and all(t in two for t in (1, 2, 8, 0x30, 0x42)), 'PSP boot loader, secure OS, SMU, ABL and DXIO firmware')
bios = directory(u32(0x20020) & BANK - 1, b'$BHD', 24)
if 0x70 in bios: bios |= directory(bios[0x70][1] & BANK - 1, b'$BL2', 24)
need(all(t in bios for t in (0x60, 0x62, 0x64, 0x65)), 'memory settings, bootblock, memory training code and data')
chipset = u32(0x20038) & BANK - 1
need(c[chipset:chipset + 4] == b'_PT_', f'chipset firmware at {chipset:#x}')
image = v[:BANK] + c
open(out, 'wb').write(image); print(hashlib.sha256(image).hexdigest(), out)
print('Nobody has started an image like this yet. Have an external programmer ready: docs/this-board.md')
