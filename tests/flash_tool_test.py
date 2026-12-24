#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test tools/b550_flash.py on flashrom's emulated MX25U25643G. The real chip is never opened.

Install, update and uninstall, each also cut off by a "power failure" in the middle of chosen erase and
program commands of every step. After each cut an own small model of the PSP looks at the chip: which of the
six BIOS directories are valid, and does the image they name unpack to the stock BIOS (with or without the
switch)? Then the same command is run again and has to finish the job.
"""
import atexit, concurrent.futures as cf, hashlib, os, pathlib, random, shutil, struct, subprocess, sys, zlib
P = pathlib.Path(__file__).resolve().parent.parent; K = 4096
T = pathlib.Path('/dev/shm')/f'b550-flashtool-{os.getuid()}-{os.getpid()}'		# in memory: hundreds of 32 MiB files
BASE = (P/'dumps/factory-F20c-live.rom').read_bytes(); DUAL = pathlib.Path(os.environ.get('B550_DUAL', P/'out/b550-dual-32M.rom')).read_bytes()
STOCK_IMG, SWITCH_IMG = (P/'re/reset-image-0x62.bin').read_bytes(), (P/'out/switch-image.bin').read_bytes()
DIRS = [0x1279000, 0x1389000, 0x1489000, 0x16d1000, 0x1861000, 0x19e1000]

def psp(c):
    """{directory: 'stock' | 'switch' | None}"""
    out, seen = {}, {}
    for d in DIRS:
        out[d] = None
        n = struct.unpack_from('<I', c, d + 8)[0]
        if c[d:d + 4] not in (b'$BHD', b'$BL2') or n > 63: continue
        a = b = 0xffff
        for (w,) in struct.iter_unpack('<H', c[d + 8:d + 16 + 24 * n]): a = (a + w) % 65535; b = (b + a) % 65535
        if struct.pack('<HH', a or 65535, b or 65535) != c[d + 4:d + 8]: continue
        for e in range(d + 16, d + 16 + 24 * n, 24):
            if c[e] != 0x62: continue
            size, src, dst = struct.unpack_from('<IQQ', c, e + 4)
            if size != 0x3c0020 or dst != 0x9c3ffe0 or not c[e + 2] & 8: break
            src = src & 0xffffff | 1 << 24
            if src not in seen:
                ln = struct.unpack_from('<I', c, src + 0x14)[0]; z = zlib.decompressobj()
                try: u = z.decompress(c[src + 256:src + 256 + min(ln, 1 << 20)]) if z else b''
                except zlib.error: u = b''
                seen[src] = {STOCK_IMG: 'stock', SWITCH_IMG: 'switch'}.get(u) if z.eof else None
            out[d] = seen[src]
    return out

class Box:
    def __init__(self, name, content):
        self.d = T/name; shutil.rmtree(self.d, ignore_errors=True); self.d.mkdir(parents=True, mode=0o700)
        self.chip = self.d/'chip.bin'; self.put(content); self.out = ''
    def put(self, c): self.chip.write_bytes(c); self.chip.chmod(0o600)
    def get(self): return self.chip.read_bytes()
    def run(self, *a, cut=None, rw=None, sfx='', **env):
        e = dict(os.environ, B550_TEST_PROGRAMMER=f'dummy:emulate=MX25U25643G,image={self.chip}{sfx}', B550_WORK=str(self.d), **env)
        for f in self.d.glob('flash-*'): shutil.rmtree(f)
        (self.d/'n').unlink(missing_ok=True)
        if cut:		# in write number cut[0], at erase/program command number cut[1]: half a command, then darkness
            w = self.d/'cut.sh'; w.write_text(f'''#!/bin/bash
n=$(($(cat {self.d}/n 2>/dev/null || echo 0) + 1)); echo $n > {self.d}/n
[ $n = {cut[0]} ] || exec {P}/tools/bin/flashrom-install "$@"
B550_POWER_CUT={cut[1]} {P}/tools/bin/flashrom-install "$@"; [ $? = 9 ] && {{ touch {self.d}/dark; kill -9 $PPID; }}
'''); w.chmod(0o700); e['B550_RW'] = str(w); (self.d/'dark').unlink(missing_ok=True)
        elif rw: e['B550_RW'] = str(rw)
        r = subprocess.run([sys.executable, P/'tools/b550_flash.py', *a], env=e, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
        self.out = r.stdout; return r.returncode
    def done(self): shutil.rmtree(self.d)

def drifted(c, seed):		# settings and board data change while the board is used
    r = random.Random(seed); c = bytearray(c)
    for a in (0x1040100, 0x1088800, 0x14aa000, 0x16d6010, 0x1e40040): c[a:a + 8] = r.randbytes(8)
    return bytes(c)
def with_ours(c, src): return b''.join([c[:0x1e42000], src[0x1e42000:]])

def cut_case(cmd, step, at):
    start = drifted(BASE if cmd == 'install' else DUAL, step * 1000 + at)
    want = with_ours(start, DUAL if cmd == 'install' else BASE)
    b = Box(f'cut-{cmd}-{step}-{at}', start); b.run(cmd, cut=(step, at)); name = f'{cmd}, power cut in write {step} at command {at}'
    if not (b.d/'dark').exists(): b.done(); return name, None, 'step has fewer commands'
    m = psp(b.get()); dead = [k for k, v in m.items() if v is None]; vals = {v for v in m.values() if v}
    ok = len(dead) <= 1 and (not dead or step in range(2, 8) or step in range(9, 15))
    rc = b.run(cmd); ok = ok and rc == 0 and b.get() == want
    r = (name, ok, ('all six directories boot ' + '/'.join(sorted(vals)) if not dead else f'only directory {dead[0]:#x} is out, the others boot ' + '/'.join(sorted(vals))) + '; second run finished the job' + ('' if ok else '\n' + b.out[-900:]))
    if ok: b.done()
    return r

def plain():
    res = []
    def t(n, ok, more=''): res.append((n, bool(ok), more))
    start = drifted(BASE, 1); b = Box('plain', start)
    t('status of the factory content', b.run('status') == 0 and 'boot image: stock' in b.out and b.get() == start, b.out)
    t('--plan writes nothing', b.run('install', '--plan') == 0 and 'PLAN ONLY' in b.out and b.get() == start, b.out)
    t('update without an install is refused', b.run('update') == 2 and b.get() == start, b.out)
    t('install', b.run('install') == 0 and b.get() == with_ours(start, DUAL), b.out); print(b.out)
    t('PSP model: six directories, all with the switch', set(psp(b.get()).values()) == {'switch'})
    t('status after it', b.run('status') == 0 and 'boot image: switch' in b.out and 'coreboot, this build' in b.out, b.out)
    t('install again: nothing to do', b.run('install') == 0 and 'NOTHING TO DO' in b.out, b.out)
    c = bytearray(b.get()); c[0x1f30000:0x1f30100] = bytes(256); c[0xa10000:0xa10020] = b'log' + bytes(29); b.put(c)
    t('update repairs coreboot only', b.run('update', B550_RW=str(P/'tools/bin/flashrom-cb')) == 0 and b.get() == with_ours(bytes(c), DUAL), b.out)
    t('log', b.run('log') == 0 and b.out.rstrip('\0\n').endswith('log'), b.out)
    t('clear-log', b.run('clear-log', B550_RW=str(P/'tools/bin/flashrom-cb')) == 0 and b.get() == with_ours(start, DUAL), b.out)
    c = bytearray(b.get()); c[0xa10000:0xa10020] = bytes(32); b.put(c)
    t('uninstall: factory content again', b.run('uninstall') == 0 and b.get() == start, b.out); print(b.out)
    b.put(DUAL[:0x1e42000] + BASE[0x1e42000:]); c = bytearray(BASE); c[0x1500000] ^= 1; b.put(c)
    t('another BIOS in the chip is refused', b.run('install') == 2 and b.get() == bytes(c), b.out)
    c = bytearray(BASE); c[0x1e50000:0x1e51000] = b'\xff' * K; b.put(c)
    t('damaged boot image: refused without --rescue', b.run('uninstall') == 2 and b.get() == bytes(c), b.out)
    t('damaged boot image: --rescue repairs it', b.run('uninstall', '--rescue') == 0 and b.get() == BASE, b.out)
    b.put(BASE)
    t('chip write protection on: refused', b.run('install', sfx=',spi_status=0x3c') == 1 and b.get() == BASE, b.out)
    t('erase refused by the chip: stops at once, stock still boots', b.run('install', sfx=',spi_blacklist=12') == 1 and 'STOPPED' in b.out and set(psp(b.get()).values()) == {'stock'}, b.out)
    b.put(BASE); w = b.d/'flaky.sh'
    w.write_text(f'#!/bin/bash\nn=$(($(cat {b.d}/n 2>/dev/null || echo 0) + 1)); echo $n > {b.d}/n\n[ $((n % 2)) = 1 ] && export B550_POWER_CUT=2\nexec {P}/tools/bin/flashrom-install "$@"\n'); w.chmod(0o700)
    t('every step fails once: repeated, finished', b.run('install', rw=w) == 0 and b.get() == DUAL and b.out.count('attempt 1') >= 10, b.out)
    b.put(BASE); r = b.d/'noise.sh'
    r.write_text(f'#!/bin/bash\n{P}/tools/bin/flashrom-install "$@"; x=$?\nwhile [ $# -gt 0 ]; do [ "$1" = -r ] && printf "$RANDOM$RANDOM" | dd of="$2" bs=1 seek=4096 conv=notrunc status=none; shift; done; exit $x\n'); r.chmod(0o700)
    t('unstable reads: nothing written', b.run('install', B550_RO=str(r)) == 1 and b.get() == BASE, b.out)
    if os.geteuid():
        e = {k: v for k, v in os.environ.items() if not k.startswith('B550_')}
        x = subprocess.run([sys.executable, P/'tools/b550_flash.py', 'install'], env=e, capture_output=True, text=True)
        t('the real chip needs root', x.returncode == 2 and 'as root' in x.stderr, x.stderr)
    b.done(); return res

def swap():		# one image in the chip, then another build over it, and back: only coreboot's area may change
    res = []; cb = str(P/'tools/bin/flashrom-cb'); a = DUAL; start = drifted(a, 7); b = Box('swap', start)
    f = bytearray(a); free = next(o for o in range(0x1ff0000, 0x1f20000, -K) if set(a[o:o + 8 * K]) == {255}); f[free:free + 8 * K] = b'\x5a' * (8 * K); f = bytes(f)
    imgs = [b.d/'one.rom', b.d/'two.rom']; [i.write_bytes(x) for i, x in zip(imgs, (a, f))]
    (b.d/'SHA256SUMS').write_text(''.join(f'{hashlib.sha256(x).hexdigest()}  {i.name}\n' for i, x in zip(imgs, (a, f))))
    def t(n, ok): res.append((n, bool(ok), b.out))
    t('the two images differ only in coreboot', a[:0x1f10000] == f[:0x1f10000] and a != f)
    t('update to the other image', b.run('update', B550_DUAL=str(imgs[1]), B550_RW=cb) == 0 and b.get() == with_ours(start, f))
    t('update back', b.run('update', B550_DUAL=str(imgs[0]), B550_RW=cb) == 0 and b.get() == start)
    for step in (1, 2, 3):
        for at in (1, 40, 900):
            b.put(start); b.run('update', cut=(step, at), B550_DUAL=str(imgs[1]))
            if not (b.d/'dark').exists(): continue
            c = b.get(); ok = set(psp(c).values()) == {'switch'} and c[:0x1f10000] == start[:0x1f10000]
            ok = ok and b.run('update', B550_DUAL=str(imgs[1])) == 0 and b.get() == with_ours(start, f)
            t(f'update, power cut in write {step} at command {at}: stock boots, second run finished', ok)
    b.done(); return res

def fence():
    res = []; b = Box('fence', BASE)
    for exe, bad in (('flashrom-cb', (0x1e42000, 0x1f0f000, 0x1279000, 0xa0f000, 0xa90000, 0xc00000, 0)), ('flashrom-install', (0x1e41000, 0x1278000, 0x127a000, 0x16d2000, 0x1020000, 0xc00000, 0))):
        for a in bad:
            img = bytearray(BASE); img[a:a + K] = bytes(x ^ 0x5a for x in img[a:a + K]); f = b.d/'w.rom'; f.write_bytes(img)
            (b.d/'l').write_text(f'{a:08x}:{a + K - 1:08x} x\n')
            r = subprocess.run([P/'tools/bin'/exe, '-p', f'dummy:emulate=MX25U25643G,image={b.chip}', '-c', 'MX25U25643G', '-l', b.d/'l', '-i', 'x', '-N', '-w', f], capture_output=True, text=True)
            res.append((f'{exe} cannot write {a:#x}', r.returncode != 0 and 'B550 BUILD: refused' in r.stdout + r.stderr and b.get() == BASE, (r.stdout + r.stderr)[-300:]))
        for a in (['-E'], ['--wp-enable', '--wp-range', '0,0x2000000']):
            r = subprocess.run([P/'tools/bin'/exe, '-p', f'dummy:emulate=MX25U25643G,image={b.chip}', '-c', 'MX25U25643G', *a], capture_output=True, text=True)
            res.append((f'{exe} refuses {a[0]}', r.returncode != 0 and b.get() == BASE, ''))
    b.done(); return res

if __name__ == '__main__':
    T.mkdir(mode=0o700); atexit.register(shutil.rmtree, T, True)
    assert set(psp(BASE).values()) == {'stock'} and set(psp(DUAL).values()) == {'switch'}
    rnd = random.Random(5); cases = []
    for cmd in ('install', 'uninstall'):
        for s in range(1, 16):
            big = s in (1, 8, 15)
            cases += [(cmd, s, x) for x in ([1, 2, rnd.randrange(3, 200), rnd.randrange(200, 3000)] if big else [1, 2, 3])]
    bad = 0; quick = '--quick' in sys.argv
    with cf.ThreadPoolExecutor(16) as ex:
        jobs = [ex.submit(plain), ex.submit(swap), ex.submit(fence)] + [ex.submit(lambda c=c: [cut_case(*c)]) for c in (cases[::7] if quick else cases)]
        for j in jobs:
            for n, ok, more in j.result():
                if ok is None: print(f'--    {n}: {more}'); continue
                bad += not ok; print(('PASS  ' if ok else 'FAIL  ') + n + (': ' + more if n.find('power cut') > 0 or not ok else ''))
    print('SOME FAILED' if bad else 'ALL PASS'); sys.exit(bool(bad))
