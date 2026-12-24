#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Show the memory settings (XMP) AMD's ABL will use, from a 32 MiB image or chip read. Read only.

  b550_ram.py IMAGE           decode the settings block (APCB) in the image
  b550_ram.py IMAGE --live    and compare with this machine's CMOS (root; reads bytes 04-07 only)
  --need-xmp                  exit 1 unless the image has XMP switched on and the voltage step that belongs to it

The stock BIOS and coreboot get the same RAM settings: ABL trains the RAM before either starts.
"""
import os, struct, sys
UPPER = 1 << 24; USER, BASE = UPPER + 0x6d6000, UPPER + 0x6d2000       # BIOS directory entries 0x60 and 0x68
NAMES = {0xe0604ce9: 'clock', 0xb2d12c4e: 'tCL', 0xb22e12f7: 'tRCDRD', 0xb3840f07: 'tRCDWR', 0xa2d655c8: 'tRP',
         0x03e98a84: 'tRAS', 0x593292be: 'overclock', 0xe5325c7b: 'failures allowed', 0x6cd36dbe: 'voltage control'}

def apcb(d):
    head, _, size = struct.unpack_from('<HHI', d, 4)
    if d[:4] != b'APCB' or not head < size <= len(d) or sum(d[:size]) & 0xff: raise ValueError('settings block damaged')
    tok, types, o = {}, {}, head
    while o < size:
        gh, gs = struct.unpack_from('<H4xI', d, o + 6); q = o + gh
        while q < o + gs:
            g, t, n = struct.unpack_from('<HHH', d, q); b = bytes(d[q+16:q+n])
            if g == 0x3000: tok.update(struct.iter_unpack('<II', b[:len(b) & ~7]))
            else: types[g, t] = b
            q += n + 3 & ~3
        o += gs
    return tok, types

def volts(step):
    """The table of Gigabyte's GenericComponentDxe for this chip: 10 mV per step around 1.20 V."""
    v = 120 + step if step <= 0x50 else 120 - (step - 0x80) if 0x81 <= step <= 0x94 else None
    return f'{v / 100:.2f} V' if v else 'not a value the stock setup uses'

def main(a):
    rom = open(a[0], 'rb').read()
    if len(rom) != 2 * UPPER: sys.exit('not a 32 MiB image')
    try: (user, _), (base, types) = apcb(rom[USER:USER+0x1000]), apcb(rom[BASE:BASE+0x4000])
    except (ValueError, struct.error) as e: print('PROBLEM:', e); return 1
    v = {n: user.get(k, base.get(k)) for k, n in NAMES.items()}
    xmp = v['overclock'] == 1 and v['clock'] is not None
    if xmp: print(f"XMP on: DDR4-{v['clock'] * 200 // 3}, {v['tCL']}-{v['tRCDRD']}-{v['tRP']}-{v['tRAS']}")
    else: print('XMP off: default speed')
    # type 0x33: ... count, CMOS index/data port and byte, then bus, address, register, byte write, from CMOS
    t = types.get((0x1704, 0x33), b'')[0x10:]
    step = len(t) >= 0x14 and t[4] & 1 and t[5] == 1 and t[6:10] == b'\x01\x72\x73\x04' and t[0xe:0x13] == b'\x00\x2a\x01\x01\x01' and v['voltage control'] == 1
    print('RAM voltage: ' + ('set before RAM training, from CMOS byte 4 to the chip at SMBus 2a' if step else 'NOT set before RAM training'))
    print(f"After {v['failures allowed']} failed starts: default RAM settings")
    bad = '--need-xmp' in a and not (xmp and step)
    if '--live' in a:
        f = os.open('/dev/port', os.O_RDWR); c = []
        keep = os.pread(f, 1, 0x72)
        for i in range(4, 8): os.pwrite(f, bytes([i]), 0x72); c.append(os.pread(f, 1, 0x73)[0])
        os.pwrite(f, keep, 0x72); os.close(f)
        ok = c[2:] == [0x5a, 0xa5]
        print(f'CMOS: voltage {c[0]:02x} ({volts(c[0])}), failed starts {c[1]}, stored settings ' + ('in use' if ok else 'NOT in use (marker missing)'))
        bad |= xmp and not (ok and c[0])
    return int(bad)

if __name__ == '__main__':
    if not sys.argv[1:] or sys.argv[1].startswith('-'): sys.exit(__doc__)
    sys.exit(main(sys.argv[1:]))
