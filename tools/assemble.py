#!/usr/bin/env python3
"""Join the factory lower bank with coreboot's upper bank and check every byte that changed."""
import hashlib, struct, sys
FACTORY_SHA = 'c86d278a4c4527a6e51d346f240a18802c053cbc9fe1a7ca859cb6f2e47b2293'
BANK, AMDFW, BIN, BIN_SIZE = 1 << 24, 0xa20000, 0xa20000, 0x20000
factory, upper, out = sys.argv[1:4]
f, u = open(factory, 'rb').read(), open(upper, 'rb').read()
def need(ok, msg):
    if not ok: sys.exit('FAIL: ' + msg)
    print('ok   ' + msg)
need(len(f) == 2 * BANK and hashlib.sha256(f).hexdigest() == FACTORY_SHA, 'base is the official Gigabyte F20c image')
need(len(u) == BANK, 'coreboot.rom is 16 MiB')
old = f[BANK:]
def fletcher32(b):
    a = c = 0xffff
    w = struct.unpack('<%dH' % (len(b) // 2), b)
    for i in range(0, len(w), 359):
        for x in w[i:i + 359]: a += x; c += a
        a = (a & 0xffff) + (a >> 16); c = (c & 0xffff) + (c >> 16)
    a = (a & 0xffff) + (a >> 16); c = (c & 0xffff) + (c >> 16)
    return c << 16 | a
allowed, dirs = set(), 0
pos = -1
for sig in (b'$BHD', b'$BL2', b'$PSP', b'$PL2'):
    pos = u.find(sig)
    while 0 <= pos < AMDFW:
        ck, n = struct.unpack_from('<II', u, pos + 4)
        step = 24 if sig[1:2] == b'B' else 16
        if 0 < n < 64 and (pos & 0xfff) == 0:
            need(fletcher32(u[pos + 8:pos + 16 + n * step]) == ck, f'{sig.decode()} at {pos:#x}: checksum ({n} entries)')
            if step == 24:
                for e in range(pos + 16, pos + 16 + n * 24, 24):
                    if u[e] not in (0x61, 0x62): continue
                    allowed |= set(range(pos + 4, pos + 8)) | set(range(e + 4, e + 24))
                    size, src, dst = struct.unpack_from('<IQQ', u, e + 4)
                    if u[e] == 0x62:
                        allowed.add(e + 2); dirs += 1
                        need(src & 0xffffff == BIN and 0 < size <= BIN_SIZE and not u[e + 2] & 8 and (dst + size) & 0xffff == 0,
                             f'  0x62 -> flash {src:#x} size {size:#x} dram {dst:#x}')
                        code = u[BIN:BIN + size]
        pos = u.find(sig, pos + 1)
apcb = old[0x6d6000:0x6d7000]; n = struct.unpack_from('<I', apcb, 8)[0]
need(apcb[:4] == b'APCB' and n == 0x1d8 and sum(apcb[:n]) & 0xff == 0, 'DRAM settings (APCB) are the factory defaults')
need(set(old[0x4a9000:0x4b7000]) == {0xff}, 'no saved DRAM training data')
need(dirs > 0, f'{dirs} reset image entries point at the bootblock')
changed = [i for i in range(AMDFW) if u[i] != old[i]]
need(set(changed) <= allowed, f'AMD firmware: only directory fields differ ({len(changed)} bytes)')
need(code[-16:] != b'\xff' * 16 and code[-16:] != bytes(16), 'reset vector is present: ' + code[-16:].hex())
image = f[:BANK] + u
need(image[:BANK] == f[:BANK], 'lower bank is the factory one, byte for byte')
open(out, 'wb').write(image)
print(hashlib.sha256(image).hexdigest(), out)
