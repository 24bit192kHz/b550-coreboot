#!/usr/bin/env python3
"""Compare the port's board tables and our dump with official Gigabyte images: crosscheck.py dump.rom official..."""
import hashlib, os, re, struct, sys, zlib
from concurrent.futures import ProcessPoolExecutor
BANK = 1 << 24
def u32(d, o): return struct.unpack_from('<I', d, o)[0]
def efs_ids(rom, b):
    """{psp id: BIOS dir / PSP dir offset} from the combo directories of one bank"""
    out = {}
    e = b + 0x20000
    if u32(rom, e) != 0x55aa55aa: return out
    for f in range(0x10, 0x2c, 4):
        p = u32(rom, e + f)
        if p in (0, 0xffffffff): continue
        o = b + (p & (BANK - 1))
        if rom[o:o+4] in (b'2PSP', b'2BHD'):
            for i in range(u32(rom, o + 8)):
                _, pid, q = struct.unpack_from('<IIQ', rom, o + 32 + i * 16)
                out.setdefault(pid, {})[rom[o:o+4].decode()] = b + (q & (BANK - 1))
    # Vermeer's BIOS directory hangs directly off EFS+0x20, not off the combo table
    o = b + (u32(rom, e + 0x20) & (BANK - 1))
    if 0xbc0b0500 in out and rom[o:o+4] == b'$BHD': out[0xbc0b0500]['$BHD'] = o
    return out
def entries(rom, o, b, seen=None):
    seen = set() if seen is None else seen
    if o in seen or rom[o:o+4] not in (b'$PSP', b'$PL2', b'$BHD', b'$BL2'): return
    seen.add(o); psp = rom[o+1:o+2] == b'P'; es = 16 if psp else 24
    for i in range(u32(rom, o + 8)):
        e = o + 16 + i * es; t, sub, fl = rom[e], rom[e+1], rom[e+2]
        sz, src = struct.unpack_from('<IQ', rom, e + 4)
        so = b + (src & (BANK - 1))
        yield ('P' if psp else 'B', t, sub, fl if not psp else 0, sz, so)
        if t in (0x40, 0x70, 0x48, 0x4a): yield from entries(rom, so, b, seen)
def unpack62(rom, sz, so):
    raw = rom[so:so+sz]
    for m in re.finditer(rb'\x78[\x01\x9c\xda]', raw[:0x400]):
        try: return zlib.decompressobj().decompress(raw[m.start():])
        except zlib.error: pass
    return raw
def cpm(d):
    """every distinct $A26/$A10/$A19/$A15 table body"""
    out = {}
    for sig in (b'$A26', b'$A10', b'$A19', b'$A15'):
        for m in re.finditer(re.escape(sig), d):
            sz, r, plat = struct.unpack_from('<III', d, m.start() + 4)
            if 0x10 < sz < 0x4000 and r == 0 and plat in (1, 0xf):
                out.setdefault(sig.decode(), []).append(hashlib.sha1(d[m.start():m.start()+sz]).hexdigest()[:10])
    return out
def pt(rom):
    o = []
    for m in re.finditer(rb'_PT_', rom):
        o.append(m.start())
    return o
def job(p):
    rom = open(p, 'rb').read(); r = {'name': os.path.basename(p), 'size': len(rom), 'ag': sorted({x.decode().split('\0')[0] for x in re.findall(rb'AGESA![ -~\0]{8,40}', rom)})}
    r['boot'] = {}
    for b in range(0, len(rom), BANK):
        for pid, dirs in efs_ids(rom, b).items():
            if '2BHD' not in dirs and '2PSP' not in dirs: continue
            es = [x for k in dirs.values() for x in entries(rom, k, b)]
            fw = {(a, t, s, f): hashlib.sha1(rom[so:so+sz]).hexdigest()[:10] for a, t, s, f, sz, so in es if t not in (0x40, 0x70, 0x48, 0x4a, 0x62, 0x63, 0x60, 0x68, 0x61, 0x04, 0x05) and sz < BANK}
            e62 = [(sz, so, f) for a, t, s, f, sz, so in es if a == 'B' and t == 0x62]
            r['boot'][(b >> 24, pid)] = {'fw': fw, '62': [(hex(sz), hex(so), hex(f)) for sz, so, f in e62], 'cpm': cpm(unpack62(rom, *e62[0][:2])) if e62 else {}}
    r['pt'] = [(hex(x), hashlib.sha1(rom[x:x+0x1c00c]).hexdigest()[:10]) for x in pt(rom)]
    return r
if __name__ == '__main__':
    with ProcessPoolExecutor(12) as ex: R = list(ex.map(job, sys.argv[1:]))
    ref = R[0]; V = 0xbc0b0500
    rk = next(k for k in ref['boot'] if k[1] == V)
    print('reference', ref['name'], 'Vermeer dir in bank', rk[0], '0x62', ref['boot'][rk]['62'], '\n tables', ref['boot'][rk]['cpm'], '\n AGESA', ref['ag'])
    for r in R:
        k = [x for x in r['boot'] if x[1] == V]
        s = f"{r['name']:28} {r['size']>>20} MiB banks/ids " + ' '.join(f'{a}:{b:08x}' for a, b in sorted(r['boot']))
        print(s)
        if not k: print('    no Vermeer entry'); continue
        me, rf = r['boot'][k[0]], ref['boot'][rk]
        t = {x: ('same' if sorted(me['cpm'].get(x, [])) == sorted(rf['cpm'][x]) else f"DIFF {me['cpm'].get(x)}") for x in rf['cpm']}
        a, b = me['fw'], rf['fw']; same = sum(a.get(x) == b[x] for x in b)
        print(f"    bank {k[0][0]}  tables {t}  AMD firmware entries equal {same}/{len(b)}  62 {me['62'][:1]}  _PT_ {r['pt']}  {r['ag'][:2]}")
