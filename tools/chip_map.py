#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Map of the whole BIOS chip: every byte gets an owner, a purpose, and how readable it is.

  chip_map.py ROM REPORT [--tsv FILE]    REPORT = UEFIExtract report of the same ROM ("UEFIExtract ROM report")

Fails (exit 1) when a byte has no explanation. Reads files only. The table contains no board IDs."""
import array, collections, lzma, math, re, struct, sys, zlib
rom = open(sys.argv[1], 'rb').read(); N = len(rom); assert N == 1 << 25, 'expects the 32 MiB image'
u32 = lambda o: struct.unpack_from('<I', rom, o)[0]
CPU = {0xBC090000: 'Zen 1/Zen+ desktop', 0xBC0A0000: 'Raven Ridge', 0xBC0A0100: 'Picasso', 0xBC0B0500: 'Zen 2/Zen 3 desktop (THIS CPU)',
       0xBC0C0000: 'Renoir', 0xBC0C0140: 'Cezanne'}
rows = []
for l in open(sys.argv[2], encoding='utf-8', errors='replace').read().splitlines()[1:]:
    p = [x.strip() for x in l.split('|')]
    if len(p) < 6 or not re.match(r'^[0-9A-F]{8}$', p[2]): continue
    dash, name = re.match(r'(-*) ?(.*)', p[5]).groups(); rows.append((int(p[2], 16), int(p[3], 16), len(dash), p[0], p[1], name, p[6] if len(p) > 6 else ''))
def entropy(d):
    c = collections.Counter(d); return -sum(v / len(d) * math.log2(v / len(d)) for v in c.values()) if d else 0.0
def unpacks(b, e):
    """True when the packed data in b..e really unpacks (zlib as AMD packs it, LZMA as AMI packs it): proof that it is readable."""
    d = rom[b:e]; got = 0; p = 0
    for m in re.finditer(rb'\x5d\0\0', d[:0x80]):
        try: return len(lzma.LZMADecompressor(lzma.FORMAT_ALONE).decompress(d[m.start():])) > len(d)
        except lzma.LZMAError: pass
    for m in re.finditer(rb'\x78[\x01\x5e\x9c\xda]', d):           # one stream, or a chain of them (boot loader stages)
        if m.start() < p: continue
        z = zlib.decompressobj()
        try: y = z.decompress(d[m.start():])
        except zlib.error: continue
        if z.eof and len(y) > 1024: p = len(d) - len(z.unused_data); got += p - m.start()
    return got > (e - b) * 0.8
# which CPU family owns an address: follow the directories (level 1 -> level 2)
owner = {}
def region(o):
    r = [(b, s) for b, s, _, t, *_ in rows if t == 'Directory region' and b <= o < b + s]; return min(r, key=lambda x: x[1]) if r else None
def follow(o, cpu, seen):
    if o in seen or rom[o:o + 4] not in (b'$PSP', b'$PL2', b'$BHD', b'$BL2'): return
    seen.add(o); r = region(o)
    if r: owner.setdefault(r, set()).add(cpu)
    es = 16 if rom[o:o + 4] in (b'$PSP', b'$PL2') else 24; bank = o & 0x1000000
    for i in range(u32(o + 8)):
        e = o + 16 + i * es; sz, src = struct.unpack_from('<IQ', rom, e + 4); a = bank + (src & 0xffffff)
        if rom[e] in (0x40, 0x70, 0x49): follow(a, cpu, seen)
        elif 0 < sz < 1 << 24 and a + sz <= N:
            r2 = region(a)
            if r2 and r2 != r: owner.setdefault(r2, set()).add(cpu)
for bank in (0, 1 << 24):
    for o in range(bank, bank + (1 << 24), 0x1000):
        if rom[o:o + 4] == b'2PSP':
            for i in range(u32(o + 8)):
                e = o + 0x20 + i * 16; pid = u32(e + 4); follow(bank + (u32(e + 8) & 0xffffff), CPU.get(pid, hex(pid)), set())
    fet = bank + 0x20000
    for k in (0x14, 0x18, 0x1c, 0x20, 0x28):                       # older pointers without a combo table
        v = u32(fet + k)
        if v not in (0, 0xffffffff, 0xfffffffe) and rom[bank + (v & 0xffffff):][:4] in (b'$PSP', b'$BHD'):
            o = bank + (v & 0xffffff); follow(o, {0x14: 'Zen 1/Zen+ desktop', 0x18: 'Zen 1/Zen+ desktop', 0x1c: 'Raven Ridge', 0x20: 'Zen 2/Zen 3 desktop (THIS CPU)'}.get(k, '?'), set())
name = ['']; own = array.array('H', [0]) * N; ident = {}
THIS = 'Zen 2/Zen 3 desktop (THIS CPU)'; LOW = 'older CPUs (lower half of the chip)'
def put(b, e, key):
    if key not in ident: ident[key] = len(name); name.append(key)
    own[b:e] = array.array('H', [ident[key]]) * (e - b)
def cpus(b):
    r = region(b); return ', '.join(sorted(owner.get(r, ()))) if r else ''
for b, s, dep, t, st, nm, txt in sorted(rows, key=lambda r: r[2]):
    e = min(N, b + s); d = rom[b:e]
    if t in ('Image', 'Region', 'Directory region', 'Padding', 'Free space'): continue
    if t == 'Volume':
        hl, _, ext = struct.unpack_from('<3H', rom, b + 0x30); put(b, b + (ext + u32(b + ext + 16) if ext else hl), ('UEFI volume and file headers', 'plain, readable', '')); continue
    if t == 'File' and st == 'Pad' and not d[24:].strip(b'\xff'): put(b, b + 24, ('UEFI volume and file headers', 'plain, readable', '')); continue
    if t in ('PSP file', 'BIOS file'):
        signed = rom[b + 0x10:b + 0x14] == b'$PS1'
        state = ('empty (reserved)' if not d.strip(b'\xff\0') else 'encrypted by AMD' if 'icrocode' in nm or (signed and u32(b + 0x18)) else
                 'packed, unpacked and read' if unpacks(b, e) else 'encrypted or packed in an unknown way' if len(d) > 0x400 and entropy(d[0x100:]) > 7.8 else 'plain, readable')
        put(b, e, (nm.split(',')[0], state, cpus(b))); continue
    if t in ('Table', 'Table entry'): put(b, e, ('AMD tables', 'plain, readable', cpus(b))); continue
    if t == 'AMD microcode': put(b, e, ('CPU microcode', 'encrypted by AMD', cpus(b))); continue
    if t.startswith('NVAR'): put(b, e, ('BIOS settings (NVRAM)', 'plain, readable', '')); continue
    if t == 'File' and st == 'Volume image':
        early = rom[b:b + 4] == b'\xc0\x6d\x3b\x3e'; put(b, e, ('Early BIOS stage' if early else 'Late BIOS stage (drivers, setup screen)', 'packed, unpacked and read' if unpacks(b, e) else 'plain, readable' if entropy(d[24:]) < 7 else 'encrypted or packed in an unknown way', LOW if b < 1 << 24 else THIS)); continue
    if t == 'Section' and own[b] and name[own[b]][0].endswith(('BIOS stage', 'screen)')): continue
    if 'ROM hole' in txt or 'ROM hole' in nm: put(b, e, ('AMI ROM hole (reserved for vendor data)', 'plain, readable' if d[24:].strip(b'\xff\0') else 'empty (reserved)', '')); continue
    put(b, e, ('UEFI tables and board data', 'plain, readable', ''))
# pieces that UEFIExtract calls "padding"
SPECIAL = []
for bank in (0, 1 << 24):
    p = u32(bank + 0x20000 + 0x38)
    if p not in (0, 0xffffffff): SPECIAL.append((bank + (p & 0xffffff), bank + (p & 0xffffff) + 0x20000, 'Chipset (Promontory) firmware', 'plain, readable'))
for b, s, _, t, st, nm, _ in rows:
    if t == 'Padding' and b'dwh_serdesC10g' in rom[b:b + s]: SPECIAL.append((b, b + s, 'PCIe link (DXIO PHY) firmware, unlisted part', 'plain, readable'))
SPECIAL.append((0x1087000, 0x1087060, 'Leftover setting record behind the settings area', 'plain, readable'))
i = 0; unknown = []; regions = []
while i < N:
    k = own[i]; j = i + 1; z = array.array('H', [k])
    step = 1 << 16                                                  # find the end of this owner quickly
    while j < N and own[j] == k:
        while step and (j + step > N or own[j:j + step] != z * step): step >>= 1
        if step: j += step
        else: break
        step = max(step, 1)
        if own[j:j + 1] != z: break
    if k: regions.append((i, j) + name[k])
    else:
        p = i
        for m in re.finditer(rb'\xff+|\x00{32,}', rom[i:j]):
            if m.end() - m.start() < 32 and m.end() + i != j: continue
            if i + m.start() > p: unknown.append((p, i + m.start()))
            regions.append((i + m.start(), i + m.end(), 'Empty', 'empty (%s)' % ('FF' if m.group()[0] else '00'), '')); p = i + m.end()
        if p < j: unknown.append((p, j))
    i = j
left = []
for b, e in unknown:
    sp = next((x for x in SPECIAL if x[0] <= b < x[1]), None)
    prev = next((x for x in rows if x[3] in ('PSP file', 'Table') and x[0] + x[1] <= b < (x[0] + x[1] + 255) & ~255), None)
    if sp: regions.append((b, e, sp[2], sp[3], cpus(b)))
    elif prev or (e - b < 0x100 and rom[e:e + 16] == b'\xff' * min(16, N - e)): regions.append((b, e, 'Tail of an AMD part (signature/rounding)', 'plain, readable', cpus(b)))
    else: left.append((b, e))
regions.sort(); assert sum(e - b for b, e, *_ in regions) + sum(e - b for b, e in left) == N, 'bytes counted twice or missed'
if '--tsv' in sys.argv:
    with open(sys.argv[sys.argv.index('--tsv') + 1], 'w') as f:
        f.write('start\tend\tsize\twhat\tstate\tused by\n')
        for b, e, *x in regions: f.write(f'{b:#09x}\t{e:#09x}\t{e - b}\t' + '\t'.join(x) + '\n')
def table(title, key):
    c = collections.Counter()
    for b, e, *x in regions: c[key(x)] += e - b
    print(f'\n{title}')
    for k, v in c.most_common(): print(f'  {v / 1024:9.1f} KiB {100 * v / N:6.2f}%  {k}')
table('What it is', lambda x: x[0]); table('Can it be read?', lambda x: x[1]); mine = collections.Counter()
for b, e, w, st, u in regions:
    if u == THIS or not u and b >= 1 << 24: mine[st] += e - b
print('\nCan it be read? Only the parts this CPU can use (upper half, shared or its own)')
for k, v in mine.most_common(): print(f'  {v / 1024:9.1f} KiB  {k}')
table('Which CPU it is for', lambda x: 'all / shared' if not x[2] else x[2])
print(f'\n{len(regions)} areas, {sum(e - b for b, e in left)} unexplained bytes')
for b, e in left[:40]: print(f'  UNEXPLAINED {b:#x}-{e:#x} {rom[b:b + 24].hex()}')
sys.exit(bool(left))
