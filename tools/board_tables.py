#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read a mainboard's PCIe lanes, reset pins and GPIOs out of an AM4 vendor BIOS file.

  board_tables.py BIOS_FILE            everything that was found, for Ryzen 3000/5000 without graphics
  board_tables.py BIOS_FILE --c        the same as C, a start for ports.c and mainboard.c
  board_tables.py BIOS_FILE --save F   also write the unpacked boot image, for other tools
  board_tables.py --image F [--c]      read an image that is already unpacked

The PSP finds the vendor BIOS through the directories of the flash. Its entry of type 0x62 is the image that
runs from DRAM. AMD's reference code keeps the wiring of the mainboard in tables there: $A26 has the PCIe
links, $A15 the pins that hold them in reset, $A10 and $A19 the GPIOs. Only reads files.
"""
import struct, sys, zlib

BANK = 1 << 24
PSP_ID = 0xbc0b0500        # Matisse and Vermeer

def u32(d, o): return struct.unpack_from('<I', d, o)[0]

def strip_capsule(d):
    """Some vendors put a header in front of the flash content. The rest has a size that is a power of two."""
    if len(d) in (16 << 20, 32 << 20): return d
    for size in (32 << 20, 16 << 20):
        if len(d) > size and any(u32(d, len(d) - size + b + 0x20000) == 0x55aa55aa for b in range(0, size, BANK)):
            print(f'// skipped {len(d) - size:#x} bytes in front of the flash content', file=sys.stderr)
            return d[len(d) - size:]
    return d

def bios_dirs(rom, bank):
    """Offsets of the BIOS directories for Matisse and Vermeer, first and second level.

    Offset 0x14 of the Embedded Firmware Structure leads to a list of PSP directories by processor ID, 0x20 to the BIOS
    directory. Files for 32 MiB chips have a second BIOS in the lower half, for the first Ryzen generations and with other
    tables. The list there does not have PSP_ID."""
    efs = bank + 0x20000
    if efs + 0x40 > len(rom) or u32(rom, efs) != 0x55aa55aa: return
    o = bank + (u32(rom, efs + 0x14) & BANK - 1)
    if rom[o:o + 4] != b'2PSP' or PSP_ID not in [u32(rom, o + 36 + i * 16) for i in range(min(u32(rom, o + 8), 16))]: return
    p = u32(rom, efs + 0x20)
    while p not in (0, 0xffffffff):
        o = bank + (p & BANK - 1); p = 0
        if rom[o:o + 4] not in (b'$BHD', b'$BL2') or u32(rom, o + 8) > 64: return
        yield o
        for e in range(o + 16, o + 16 + u32(rom, o + 8) * 24, 24):
            if rom[e] == 0x70: p = u32(rom, e + 8)

def boot_images(rom):
    """The unpacked entries of type 0x62, without repeats."""
    done = set()
    for bank in range(0, len(rom), BANK):
        for o in bios_dirs(rom, bank):
            for e in range(o + 16, o + 16 + u32(rom, o + 8) * 24, 24):
                size, src = struct.unpack_from('<IQ', rom, e + 4)
                at = bank + (src & BANK - 1)
                if rom[e] != 0x62 or size in (0, 0xffffffff) or at in done: continue
                done.add(at)
                data = rom[at:at + size]
                if rom[e + 2] & 8:            # compressed: 256 bytes of header, then zlib
                    try: data = zlib.decompressobj().decompress(rom[at + 0x100:at + 0x100 + BANK])
                    except zlib.error as x: print(f'// {at:#x}: {x}', file=sys.stderr); continue
                print(f'// boot image at {at:#x}, {len(data):#x} bytes unpacked', file=sys.stderr)
                yield data

def tables(d, sig):
    i = d.find(sig)
    while i >= 0:
        if i + 16 <= len(d):
            size, reserved, platform = struct.unpack_from('<III', d, i + 4)
            if 0x10 < size < 0x4000 and reserved == 0 and platform < 0x100 and i + size <= len(d): yield i, size
        i = d.find(sig, i + 1)

def links(d, h, size):
    """$A26: one topology per 0x1a4 bytes, each entry with lanes, root port and reset group"""
    out = []
    for o in range(h + 0x18, h + size - 20, 0x1a4):
        kind, _, last, first, group = d[o:o + 5]
        out.append(dict(kind=kind, lanes=(min(first, last), max(first, last)), group=group, dev=d[o + 8] >> 3, fn=d[o + 9] & 7,
                        present=d[o + 8] & 1, raw=d[o:o + 24]))
    return [x for x in out if any(x['raw'][:20])]

def resets(d, h, size):
    """$A15: {reset group: GPIO}, from the entries that assert a reset"""
    out = {}
    for o in range(h + 16, h + size - 3, 4):
        if d[o] == 0xff: break
        group, action, _, pin = d[o:o + 4]
        if action == 0 and group: out.setdefault(group, pin)
    return out

def pins(d, h, size):
    out = []
    for o in range(h + 16, h + size - 3, 4):
        pin, attr = struct.unpack_from('<HH', d, o)
        if pin & 0xff == 0xff: break
        out.append((pin, attr))
    return out

def describe(attr):
    """Bits 8-10: function of the pin. Without bit 3, bits 1-0 set the direction and the level. With bit 7, bits 2, 5, 6 the pulls."""
    pull = ('pull-up' if attr & 0x20 else 'pull-down' if attr & 0x40 else 'no pull') if attr & 0x80 else 'pull unchanged'
    level = 'function or input' if attr & 8 else 'input' if attr & 2 else 'output high' if attr & 1 else 'output low'
    return f'function {attr >> 8 & 7}, {level}, {pull}'

def macro(pin, attr):
    if pin > 255: return f'/* pin {pin} is not a GPIO of the CPU: {describe(attr)} */'
    if not attr & 0x80: return f'/* TODO: GPIO_{pin}, {describe(attr)}. See /sys/kernel/debug/gpio */'
    pull = 'PULL_UP' if attr & 0x20 else 'PULL_DOWN' if attr & 0x40 else 'PULL_NONE'
    if attr & 8: return f'/* TODO: function {attr >> 8 & 7} of GPIO_{pin}, {pull}. Name in soc/gpio.h */'
    if attr & 2: return f'PAD_GPI(GPIO_{pin}, {pull}),'
    return f'PAD_GPO(GPIO_{pin}, {"HIGH" if attr & 1 else "LOW"}),'

def main():
    args = sys.argv[1:]
    as_c = '--c' in args
    if as_c: args.remove('--c')
    save = None
    if '--save' in args: i = args.index('--save'); save = args[i + 1]; del args[i:i + 2]
    if len(args) == 2 and args[0] == '--image': images = [open(args[1], 'rb').read()]
    elif len(args) == 1 and not args[0].startswith('-'):
        rom = strip_capsule(open(args[0], 'rb').read())
        images = [d for d in boot_images(rom) if b'$A26' in d]
    else: sys.exit(__doc__)
    if not images: sys.exit('No boot image with AMD\'s board tables. Is this a complete AM4 BIOS file?')
    d = images[0]
    if save: open(save, 'wb').write(d)

    # Images hold a set of tables for each kind of processor. The one with a link at lanes 16-31 is for Matisse and Vermeer.
    sets = [(h, links(d, h, s)) for h, s in tables(d, b'$A26')]
    groups = [(h, resets(d, h, s)) for h, s in tables(d, b'$A15')]
    gpio = {sig: [(h, pins(d, h, s)) for h, s in tables(d, sig)] for sig in (b'$A10', b'$A19')}
    if not as_c:
        for h, ls in sets:
            print(f'\n$A26 at {h:#x}: links')
            for i, x in enumerate(ls):
                a, b = x['lanes']
                print(f'  [{i:2}] type {x["kind"]} lanes {a:2}-{b:2}  root port {x["dev"]:02x}.{x["fn"]}  reset group {x["group"]:#04x}  raw {x["raw"].hex(" ", 4)}')
        for h, g in groups: print(f'\n$A15 at {h:#x}: reset group -> GPIO  ' + ', '.join(f'{k:#04x} -> {v}' for k, v in g.items()))
        for sig, ts in gpio.items():
            for h, ps in ts:
                print(f'\n{sig.decode()} at {h:#x}: pins')
                for p, a in ps: print(f'  GPIO{p:<4} {a:#06x}  {describe(a)}')
        return
    at, main_set = next(((h, ls) for h, ls in sets if any(x['lanes'] == (16, 31) for x in ls)), (0, []))
    if not main_set or not groups: sys.exit('No links at lanes 16-31: this image has no tables for Matisse and Vermeer. Look at the output without --c.')
    def near(ts): return min(ts, key=lambda t: abs(t[0] - at), default=(0, []))         # the tables of one set are neighbours
    reset = near(groups)[1]
    print('/* From the vendor BIOS. Check each link against the slots of the board and `lspci -t`. */')
    print('static const struct vermeer_pcie_port ports[] = {')
    seen = set()
    for x in main_set:
        if not x['dev'] or x['lanes'] in seen: continue
        if x['group'] not in reset: print(f'\t/* lanes {x["lanes"]}, {x["dev"]:02x}.{x["fn"]}: no GPIO for reset group {x["group"]:#x} */'); continue
        seen.add(x['lanes']); a, b = x['lanes']; chipset = x['lanes'] == (8, 11)
        if any(a >= p and b <= q and (a, b) != (p, q) for p, q in seen): continue        # a part of a wider slot
        print(f'\t{{\n\t\t.first_lane = {a},\n\t\t.last_lane = {b},\n\t\t.devfn = PCI_DEVFN({x["dev"]}, {x["fn"]}),\n\t\t.reset_gpio = GPIO_{reset[x["group"]]},'
              + ('\n\t\t.chipset = true,' if chipset else '') + '\n\t},')
    print('};\n\nstatic const struct soc_amd_gpio gpio_table[] = {')
    for sig in gpio:
        h, ps = near(gpio[sig]); print(f'\t/* {sig.decode()} at {h:#x} */')
        for p, a in ps: print('\t' + macro(p, a))
    print('};')

main()
