#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Put the boot switch (hook/) into the stock BIOS and coreboot into the free end of the flash.

  make_dual.py BASE.rom COREBOOT.rom HOOK.bin AMDZ OUTDIR

BASE is the board's own dump. Writes OUTDIR/b550-dual-32M.rom and the two parts that differ:
  dual-switch.bin    0x1e42000-0x1f0e000  the stock BIOS image, recompressed, with the switch
  dual-coreboot.bin  0x1f10000-0x2000000  header, bootblock, FMAP, CBFS
and checks that nothing else changed.
"""
import hashlib, pathlib, struct, subprocess, sys, zlib
base_p, cb_p, hook_p, amdz, out = sys.argv[1:6]
P = pathlib.Path(__file__).resolve().parent.parent
BLOB, BLOB_END, CB, FLASH = 0x1e42000, 0x1f0e000, 0x1f10000, 0x2000000
DST, SIZE, LOG, LOG_END = 0x9c3ffe0, 0x3c0020, 0xa10000, 0xa90000
H = {}
for l in (P/'hook/hook.h').read_text().splitlines():
    w = l.split()
    if len(w) > 2 and w[0] == '#define':
        try: H[w[1]] = int(w[2], 0)
        except ValueError: pass
def need(ok, msg):
    if not ok: sys.exit('FAIL: ' + msg)
    print('ok   ' + msg)

base, cb, hook = (open(p, 'rb').read() for p in (base_p, cb_p, hook_p))
need(len(base) == FLASH and len(cb) == FLASH // 2, 'sizes: 32 MiB flash, 16 MiB coreboot.rom')

# What the PSP loads: every BIOS directory of the upper bank must point at this one image
entries = 0
for sig in (b'$BHD', b'$BL2'):
    pos = base.find(sig, 1 << 24)
    while pos >= 0:
        n = struct.unpack_from('<I', base, pos + 8)[0]
        if n < 64 and pos & 0xfff == 0:
            for e in range(pos + 16, pos + 16 + n * 24, 24):
                if base[e] == 0x62:
                    flags, size, src, dst = base[e + 2], *struct.unpack_from('<IQQ', base, e + 4)
                    if src == 0xffffffff or size in (0, 0xffffffff): continue
                    need((size, src & 0xffffff, dst, flags & 8) == (SIZE, BLOB & 0xffffff, DST, 8), f'BIOS directory {pos:#x}: compressed image at {src:#x}, {size:#x} bytes to {dst:#x}')
                    entries += 1
        pos = base.find(sig, pos + 1)
need(entries >= 1, f'{entries} directories, all with the same image')

old_len = struct.unpack_from('<I', base, BLOB + 0x14)[0]
head = bytearray(base[BLOB:BLOB + 0x100])
need(not any(head[:0x14] + head[0x18:]), 'header of the compressed image: only the length is set')
stock = zlib.decompress(base[BLOB + 0x100:BLOB + 0x100 + old_len])
need(len(stock) == SIZE and stock == (P/'re/reset-image-0x62.bin').read_bytes(), 'unpacked stock image is the one that was analysed')

seg = SIZE - 0x10000
at, room = H['HOOK_OFFSET'], 0xb000 - H['HOOK_OFFSET']
need(DST + seg == H['HOOK_SEGMENT'] and (DST + SIZE) & 0xffff == 0, 'reset segment is where the switch was linked')
need(0 < len(hook) <= room and set(stock[seg + at:seg + 0xb000]) == {0xff}, f'switch: {len(hook)} bytes into {room} bytes of padding')
need(stock[-16:-11] == b'\x90\x90\xe9' + struct.pack('<H', (H['STOCK_ENTRY'] - 0xfff5) & 0xffff), f'stock reset vector jumps to {H["STOCK_ENTRY"]:#x}')
new = bytearray(stock)
new[seg + at:seg + at + len(hook)] = hook
new[-13:-11] = struct.pack('<H', (at - 0xfff5) & 0xffff)
diff = [i for i in range(SIZE) if new[i] != stock[i]]
need(all(seg + at <= i < seg + at + len(hook) or i in (SIZE - 13, SIZE - 12) for i in diff), f'unpacked image: {len(diff)} bytes changed, all in the switch and the jump')

stream = subprocess.run([amdz], input=bytes(new), stdout=subprocess.PIPE, check=True).stdout
need(zlib.decompress(stream) == new, f'recompressed: {len(stream):#x} bytes (Gigabyte: {old_len:#x}), unpacks correctly with zlib-ng')
tmp = pathlib.Path(out)/'switch-image.bin'; tmp.write_bytes(new)
need(subprocess.run([amdz, '-t', str(tmp)], input=stream).returncode == 0, 'unpacks correctly with classic zlib and with puff')
need(stream[:2] == base[BLOB + 0x100:BLOB + 0x102] == b'\x78\xda', 'same zlib header as the original (level 9, 32 KiB window)')
again = subprocess.run([amdz], input=stock, stdout=subprocess.PIPE, check=True).stdout
orig = base[BLOB + 0x100:BLOB + 0x100 + old_len]
need(again == orig, f'our packer gives Gigabyte\'s file bit for bit when it packs the untouched image ({old_len} bytes)')
same = next(i for i in range(min(len(stream), old_len)) if stream[i] != orig[i])
print(f'     (the changed image starts with the same {same} bytes as Gigabyte\'s, {100 * same / old_len:.1f} %)')
struct.pack_into('<I', head, 0x14, len(stream))
blob = bytes(head) + stream
need(len(blob) <= BLOB_END - BLOB, 'fits in its place')
blob = blob.ljust(BLOB_END - BLOB, b'\xff')

# coreboot's part
need(set(base[CB:]) == {0xff}, 'the end of the flash is empty in the dump')
need(set(base[LOG:LOG_END]) == {0xff}, f'log area {LOG:#x}-{LOG_END:#x} is empty in the dump')
part = bytearray(cb[CB - (1 << 24):])
hdr, src = H['HEADER_ADDR'] & 0xffffff, H['HEADER_ADDR'] + 0x1000
need(hdr == CB & 0xffffff and set(part[:0x1000]) == {0xff}, 'header block is free')
boot = bytes(part[0x1000:0x9000]).rstrip(b'\xff')
boot = boot.ljust((len(boot) + 0xfff) // 0x1000 * 0x1000, b'\xff')
end = 0xa280000
need(0x4000 <= len(boot) <= H['MAX_LEN'], f'bootblock {len(boot):#x} bytes -> {end - len(boot):#x}-{end:#x}')
need(boot[-16] in (0xe9, 0xeb), 'its last 16 bytes start with a jump: ' + boot[-16:].hex())
s = 0
for w in struct.unpack(f'<{len(boot) // 4}I', boot): s = ((s << 1 | s >> 31) + w) & 0xffffffff
h = bytearray(struct.pack('<8s4I', b'B550CB01', src, end - len(boot), len(boot), s).ljust(64, b'\0'))
struct.pack_into('<I', h, 60, -sum(struct.unpack('<16I', h)) & 0xffffffff)
part[:64] = h
need(H['DST_MIN'] <= end - len(boot) and end <= H['DST_MAX'], 'copy target is inside what the switch accepts')
need(set(part[64:0x1000]) == {0xff}, 'header written')
need(bytes(part[0x9000:0x9008]) == b'__FMAP__', 'FMAP in place')

image = bytearray(base); image[BLOB:BLOB_END] = blob; image[CB:] = part
changed = [a for a in range(0, FLASH, 0x1000) if image[a:a + 0x1000] != base[a:a + 0x1000]]
need(all(BLOB <= a < BLOB_END or a >= CB for a in changed), f'{len(changed)} of 8192 blocks change, all inside the two parts')
o = pathlib.Path(out)
for name, data in (('b550-dual-32M.rom', image), ('dual-switch.bin', blob), ('dual-coreboot.bin', part)):
    f = o/name; f.write_bytes(data); f.chmod(0o600)
    print(hashlib.sha256(data).hexdigest(), f)
