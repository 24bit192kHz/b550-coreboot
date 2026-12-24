#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Put coreboot next to the stock BIOS in the BIOS chip of the running B550 AORUS ELITE V2, or take it out again.

  b550_flash.py status       read the chip twice and say what is in it. Writes nothing.
  b550_flash.py install      stock + boot switch + coreboot
  b550_flash.py update       only coreboot's own area (needs an installed switch)
  b550_flash.py uninstall    back to the factory content, byte for byte, in every block this project uses
  b550_flash.py log          read only coreboot's log area and print it. Writes nothing.
  b550_flash.py clear-log    erase coreboot's log area (it holds several starts)

Options: --plan   show the steps and stop, writes nothing
         --rescue go on although the boot image in the chip is not a known one (after a failed write)

How install and uninstall stay safe: the image the PSP boots (816 KiB) is never rewritten while the PSP would
boot from it. First Gigabyte's own, unmodified image is copied into the empty end of the chip. Then the six
directory blocks are pointed at that copy, one 4 KiB block at a time. Then the original place is rewritten, and
the directories are put back. A power cut at any moment leaves a bootable stock BIOS, except during the
rewrite of the one directory block this CPU uses (well under a second, twice).
If anything stops half way: run the same command again, it continues from what is in the chip.
"""
import atexit, fcntl, hashlib, os, pathlib, re, signal, struct, subprocess, sys, time, zlib
P = pathlib.Path(__file__).resolve().parent.parent
FLASH, K4 = 1 << 25, 4096
BLOB, BLOB_END, COPY, COPY_END, CB = 0x1e42000, 0x1f0e000, 0x1f0e000, 0x1fda000, 0x1f10000
LOG, LOG_END, CHIP = 0xa10000, 0xa90000, 'MX25U25643G'
DIRS = (0x1861000, 0x1389000, 0x19e1000, 0x1489000, 0x16d1000, 0x1279000)
# blocks the stock BIOS and the PSP write by themselves: settings, fTPM, memory training, board data
VENDOR_DATA = ((0x1037000, 0x10e8000), (0x1499000, 0x14b7000), (0x16d4000, 0x16d7000), (0x1e3f000, 0x1e41000))
TEST = os.environ.get('B550_TEST_PROGRAMMER')		# dummy:... = flashrom's emulated chip
prog = TEST or 'internal'

def die(m, code=2): sys.exit(print('REFUSED: ' + m, file=sys.stderr) or code)
def blocks(a, b): return range(a, b, K4)
def sha(b): return hashlib.sha256(b).hexdigest()

def fletcher32(b):
    a = c = 0xffff
    for (x,) in struct.iter_unpack('<H', b): a = (a + x) % 65535; c = (c + a) % 65535
    return (c or 65535) << 16 | (a or 65535)

def dir_entries(d):
    n = struct.unpack_from('<I', d, 8)[0]
    return [e for e in range(16, 16 + n * 24, 24) if d[e] == 0x62 and struct.unpack_from('<I', d, e + 4)[0] not in (0, 0xffffffff)] if n < 64 else []

def redirect(d, to):
    """The same directory with its 0x62 entry reading from another place in the chip."""
    d = bytearray(d); es = dir_entries(d); n = struct.unpack_from('<I', d, 8)[0]
    assert len(es) == 1 and fletcher32(d[8:16 + n * 24]) == struct.unpack_from('<I', d, 4)[0]
    src = struct.unpack_from('<Q', d, es[0] + 8)[0]
    assert src & 0xffffff == BLOB & 0xffffff
    struct.pack_into('<Q', d, es[0] + 8, src & ~0xffffff | to & 0xffffff)
    struct.pack_into('<I', d, 4, fletcher32(d[8:16 + n * 24]))
    return bytes(d)

class Images:
    def __init__(self):
        self.base = (P/'dumps/factory-F20c-live.rom').read_bytes()
        line = [l.split()[0] for l in (P/'dumps/SHA256SUMS').read_text().splitlines() if l.endswith('factory-F20c-live.rom')]
        if len(self.base) != FLASH or line != [sha(self.base)]: die('the backup in dumps/ does not match dumps/SHA256SUMS')
        self.stock = self.base[BLOB:BLOB_END]
        self.dirs = {d: self.base[d:d + K4] for d in DIRS}
        self.flipped = {d: redirect(self.dirs[d], COPY) for d in DIRS}
        self.dual = self.switch = self.cb = None
    def load_dual(self):
        f = pathlib.Path(os.environ.get('B550_DUAL', P/'out/b550-dual-32M.rom'))
        self.dual = f.read_bytes(); sums = f.parent/'SHA256SUMS'
        if sha(self.dual) not in (sums.read_text() if sums.exists() else ''): die(f'{f} is not listed in {sums}')
        self.switch, self.cb = self.dual[BLOB:BLOB_END], self.dual[CB:]
        ours = lambda a: BLOB <= a < BLOB_END or a >= CB
        if any(self.dual[a:a + K4] != self.base[a:a + K4] for a in blocks(0, FLASH) if not ours(a)): die('the image changes blocks outside its two areas')
        s, o = unpack(self.switch), unpack(self.stock)
        if not s or not o or len(s) != len(o) or sum(x != y for x, y in zip(s, o)) > 1024: die('the boot image with the switch does not unpack to the stock one plus the switch')
        if self.cb[:8] != b'B550CB01' or sum(struct.unpack('<16I', self.cb[:64])) & 0xffffffff: die('coreboot header')

def unpack(b):
    try:
        n = struct.unpack_from('<I', b, 0x14)[0]
        if any(b[:0x14] + b[0x18:0x100]) or not 0 < n <= len(b) - 0x100: return None
        z = zlib.decompressobj(); out = z.decompress(b[0x100:0x100 + n])
        return out if z.eof and len(out) == 0x3c0020 else None
    except (zlib.error, struct.error): return None

def show_state(c, im):
    """What is in the chip, as (boot image, copy, directories, coreboot)."""
    b = c[BLOB:BLOB_END]
    boot = 'stock' if b == im.stock else 'switch' if im.switch and b == im.switch else 'other switch' if (u := unpack(b)) and like_stock(u, im) else 'UNKNOWN'
    copy = c[COPY:COPY_END] == im.stock
    d = {x: 'original' if c[x:x + K4] == im.dirs[x] else 'copy' if c[x:x + K4] == im.flipped[x] else 'DAMAGED' for x in DIRS}
    a = c[CB:]
    cb = 'none' if set(c[COPY:]) == {255} else 'this build' if im.cb and a == im.cb else 'another build' if a[:8] == b'B550CB01' else 'partial'
    return boot, copy, d, cb

def like_stock(u, im):
    o = unpack(im.stock); return len(u) == len(o) and sum(x != y for x, y in zip(u, o)) <= 1024

def describe(s):
    boot, copy, d, cb = s
    return (f'boot image: {boot}; directories: ' + ('all original' if set(d.values()) == {'original'} else ', '.join(f'{k:#x} {v}' for k, v in d.items()))
            + f'; end of the chip: ' + ('copy of the stock image' if copy else {'none': 'empty', 'partial': 'unfinished write'}.get(cb, 'coreboot, ' + cb)))

def plan(cmd, c, im, rescue):
    """List of (name, start, new content, critical). Works from any state an interrupted run can leave."""
    boot, copy, d, cb = show_state(c, im)
    empty = lambda n: b'\xff' * n
    if cmd == 'clear-log': return [('erase coreboot\'s log', LOG, empty(LOG_END - LOG), 0)] if set(c[LOG:LOG_END]) != {255} else []
    if cmd == 'update':
        if boot not in ('switch', 'other switch') or set(d.values()) != {'original'}: die('update needs a finished install. ' + describe((boot, copy, d, cb)))
        return [('coreboot', CB, im.cb, 0)] if c[CB:] != im.cb else []
    want, end = (im.switch, empty(CB - COPY) + im.cb) if cmd == 'install' else (im.stock, empty(FLASH - COPY))
    orig, steps = set(d.values()) == {'original'}, []
    if c[BLOB:BLOB_END] != want:
        if boot == 'UNKNOWN' and orig and not rescue: die('the boot image in the chip is neither Gigabyte\'s F20c nor one with our switch. Another BIOS version? If a write went wrong, use --rescue.')
        if not copy:
            if not orig and boot == 'UNKNOWN' and not rescue: die('neither the boot image nor its copy is good. Use --rescue to repair.')
            if not orig and boot != 'UNKNOWN': steps += [(f'directory {x:#x} back to the original', x, im.dirs[x], 1) for x in DIRS if d[x] != 'original']; d = dict.fromkeys(DIRS, 'original')
            steps.append(('copy of the stock boot image into the empty end of the chip', COPY, im.stock, 0))
        steps += [(f'directory {x:#x} to the copy', x, im.flipped[x], 1) for x in DIRS if d[x] != 'copy']
        steps.append(('boot image ' + ('with the switch' if cmd == 'install' else '(Gigabyte\'s original)'), BLOB, want, 0))
        d = dict.fromkeys(DIRS, 'copy')
    steps += [(f'directory {x:#x} back to the original', x, im.dirs[x], 1) for x in DIRS if d[x] != 'original']
    if c[COPY:] != end or steps: steps.append(('coreboot' if cmd == 'install' else 'erase the end of the chip', COPY, end, 0))
    if cmd == 'uninstall' and set(c[LOG:LOG_END]) != {255}: steps.append(('erase coreboot\'s log', LOG, empty(LOG_END - LOG), 0))
    return steps

class Chip:
    def __init__(self, work, log):
        self.work, self.log = work, log
        self.ro = pathlib.Path(os.environ.get('B550_RO', P/'tools/bin'/('flashrom-install' if TEST else 'flashrom-readonly')))
        self.rw = {k: P/'tools/bin'/v for k, v in (('install', 'flashrom-install'), ('update', 'flashrom-cb'))}
        for k in self.rw: self.rw[k] = pathlib.Path(os.environ.get('B550_RW', self.rw[k]))
    def run(self, exe, *a):
        cmd = [str(exe), '-p', prog, '-c', CHIP, *map(str, a)]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', start_new_session=True)
        self.log.write(f'--- {time.strftime("%H:%M:%S")} {" ".join(cmd)}\n{r.stdout}exit {r.returncode}\n'); self.log.flush(); os.fsync(self.log.fileno())
        return r
    def layout(self, a, b):
        f = self.work/'layout'; f.write_text(f'{a:08x}:{b - 1:08x} part\n'); return ['-l', f, '-i', 'part']
    def read(self, a=0, b=FLASH):
        f = self.work/'read.rom'; f.unlink(missing_ok=True)
        r = self.run(self.ro, *(self.layout(a, b) if (a, b) != (0, FLASH) else []), '-r', f)
        if r.returncode or not f.exists() or f.stat().st_size != FLASH: return None
        d = f.read_bytes(); f.unlink(); return d[a:b]
    def read_twice(self, a=0, b=FLASH):
        x, y = self.read(a, b), self.read(a, b)
        return x if x is not None and x == y else None
    def write(self, which, chip, a, data):
        img = bytearray(chip); img[a:a + len(data)] = data
        f = self.work/'write.rom'; f.write_bytes(img); f.chmod(0o600)
        r = self.run(self.rw[which], *self.layout(a, a + len(data)), '-N', '-w', f); f.unlink()
        return r.returncode == 0

def main():
    args = sys.argv[1:]; opts = {a for a in args if a.startswith('--') and a in ('--plan', '--rescue')}
    phrase = next((a[10:] for a in args if a.startswith('--confirm=')), None)
    rest = [a for a in args if a not in opts and not a.startswith('--confirm=')]
    if len(rest) != 1 or rest[0] not in ('status', 'install', 'update', 'uninstall', 'clear-log', 'log'): sys.exit(__doc__)
    cmd = rest[0]
    if prog != 'internal' and not prog.startswith('dummy:'): die(f'unknown programmer {prog}')
    real = prog == 'internal'
    if real:
        if os.geteuid(): die('run this as root')
        board = open('/sys/class/dmi/id/board_name').read().strip()
        if board != 'B550 AORUS ELITE V2': die(f'this is a {board!r}')
        if subprocess.run(['sha256sum', '-c', '--quiet', 'SHA256SUMS'], cwd=P/'tools/bin').returncode: die('tools/bin does not match its SHA256SUMS')
    else: print('TEST against flashrom\'s emulated chip, no hardware is touched.')
    if subprocess.run(['pgrep', '-f', r'^\S*(flashrom|flashprog)[^/ ]*( |$)'], stdout=subprocess.DEVNULL).returncode == 0 and real: die('another flashrom is running')
    top = pathlib.Path(os.environ.get('B550_WORK', P/'dumps')); lock = open(top/'.b550_flash.lock', 'w')
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: die('another run is active')
    os.umask(0o077)
    work = top/f'flash-{time.strftime("%Y%m%d-%H%M%S")}-{cmd}{"-plan" if "--plan" in opts else ""}'; n = 0
    while work.exists(): n += 1; work = work.with_name(work.name.split('+')[0] + f'+{n}')
    work.mkdir(mode=0o700)
    if not os.geteuid():		# run as root: the files still belong to the owner of the project
        own = P.stat()
        atexit.register(lambda: [os.chown(f, own.st_uid, own.st_gid) for f in (top/'.b550_flash.lock', work, *work.iterdir())])
    log = open(work/'log.txt', 'w'); chip = Chip(work, log)
    def say(m):
        log.write(m + '\n'); log.flush()
        try: print(m, flush=True)
        except OSError: pass			# a closed terminal must not stop a write half way
    im = Images()
    if cmd not in ('uninstall', 'log') and (cmd != 'status' or (P/'out/b550-dual-32M.rom').exists()): im.load_dual()

    r = chip.run(chip.ro, '--wp-status')
    if r.returncode or not re.search(r'Protection mode: disabled', r.stdout) or 'length=0x00000000' not in r.stdout:
        die(f'the chip did not answer, or its write protection is on. See {work}/log.txt', 1)
    if cmd == 'log':
        d = chip.read_twice(LOG, LOG_END)
        if d is None: die(f'the log could not be read twice with the same result. See {work}/log.txt', 1)
        f = work/'coreboot-log.bin'; f.write_bytes(d); say(f'kept as {f}')
        sys.exit(subprocess.run([sys.executable, P/'tools/showlog.py', f]).returncode)
    t = time.time(); cur = chip.read_twice()
    if cur is None: die(f'the chip could not be read twice with the same result. Nothing was written. See {work}/log.txt', 1)
    keep = work/'before.rom'; keep.write_bytes(cur); keep.chmod(0o400)
    say(f'chip read twice, identical ({time.time() - t:.0f} s). Kept as {keep}')
    state = show_state(cur, im); say(describe(state))
    ours = set(DIRS) | set(blocks(BLOB, FLASH)) | set(blocks(LOG, LOG_END))
    drift = [a for a in blocks(0, FLASH) if a not in ours and cur[a:a + K4] != im.base[a:a + K4]]
    odd = [a for a in drift if not any(x <= a < y for x, y in VENDOR_DATA)]
    say(f'vendor areas: {len(drift)} blocks of settings and board data changed since the backup' if drift else 'vendor areas: identical to the backup')
    if odd: say('blocks that should never change DIFFER: ' + ' '.join(map(hex, odd[:12])))
    if set(cur[LOG:LOG_END]) != {255}: say('coreboot has written a log (b550_flash.py log)')
    if cmd == 'status': sys.exit(1 if odd or 'UNKNOWN' in state or 'DAMAGED' in state[2].values() else 0)
    if odd: die('this chip does not hold the BIOS of the backup. Nothing was written.')

    steps = plan(cmd, cur, im, '--rescue' in opts)
    if not steps: say('NOTHING TO DO: the chip already holds this.'); sys.exit(0)
    say('steps:')
    after = bytearray(cur)
    for i, (name, a, data, crit) in enumerate(steps, 1):
        ch = sum(after[x:x + K4] != data[x - a:x - a + K4] for x in blocks(a, a + len(data)))
        after[a:a + len(data)] = data
        say(f'  {i:2}. {name}  ({a:#x}, {ch * 4} KiB)' + ('  *' if crit else ''))
    if any(s[3] for s in steps): say('  * = one 4 KiB block. A power cut in just that moment, on the block this CPU uses, needs the external programmer.')
    if '--plan' in opts: say('PLAN ONLY: nothing was written.'); sys.exit(0)

    if real:
        sys.path.insert(0, str(P/'tools')); import b550_boot
        if b550_boot.armed(b550_boot.Cmos()): die('a coreboot start is armed. Run "tools/b550_boot.py off" first.')
    code = 'WRITE ' + sha(b''.join(struct.pack('<I', a) + d for _, a, d, _ in steps))[:8]
    if real:
        say(f'This writes the BIOS chip of THIS computer. Way back if it stops booting: external programmer with {P}/dumps/factory-F20c-live.rom.')
        if phrase is None and sys.stdin.isatty(): phrase = input(f'Type {code} to go on: ')
        if phrase != code: die(f'not confirmed (needed: {code})')
        # no restart, sleep or power button while this runs; real-time priority so that a busy desktop does not stretch a step
        inhibit = subprocess.Popen(['systemd-inhibit', '--what=shutdown:sleep:idle:handle-power-key:handle-suspend-key', '--who=b550_flash', '--why=writing the BIOS chip', '--mode=block', 'sleep', '3600'])
        try: os.sched_setscheduler(0, os.SCHED_RR, os.sched_param(10))
        except OSError as e: say(f'(no real-time priority: {e})')
        efi = '/sys/firmware/efi/efivars'
        ro = os.path.ismount(efi) and subprocess.run(['mount', '-o', 'remount,ro', efi]).returncode == 0
    else: inhibit, ro = None, False
    for s in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM, signal.SIGPIPE, signal.SIGTSTP): signal.signal(s, signal.SIG_IGN)
    code = 1
    try:
        for i, (name, a, data, crit) in enumerate(steps, 1):
            t = time.time()
            for attempt in range(1, 4):
                ok = chip.write('install' if cmd in ('install', 'uninstall') else 'update', cur, a, data)
                got = chip.read(a, a + len(data))
                if got == data: break
                say(f'  {i:2}. {name}: attempt {attempt} did not give the right content (flashrom said {"ok" if ok else "error"})')
                if attempt == 3:
                    say('STOPPED. DO NOT RESTART OR POWER OFF THIS COMPUTER. ' + ('Run the same command again.' if got is not None else 'The chip does not answer.') + f' Log: {work}/log.txt'); return 1
                time.sleep(1)
            cur = cur[:a] + data + cur[a + len(data):]
            say(f'  {i:2}. {name}: written and read back ({time.time() - t:.1f} s)')
        got = chip.read_twice()
        if got is None: say(f'The last full read failed. DO NOT RESTART before "status" works. Log: {work}/log.txt'); return 1
        bad = [x for x in blocks(0, FLASH) if got[x:x + K4] != cur[x:x + K4] and not any(lo <= x < hi for lo, hi in VENDOR_DATA)]
        if bad: say('DIFFERENT FROM WHAT IT SHOULD BE at ' + ' '.join(map(hex, bad[:12])) + '. DO NOT RESTART before this is understood.'); return 1
        f = work/'after.rom'; f.write_bytes(got); f.chmod(0o400)
        say('DONE. ' + describe(show_state(got, im)) + f'. The whole chip was read twice and is as intended. Kept as {f}'); code = 0
        if cmd == 'install': say('The next start is still stock. Then: tools/b550_boot.py check')
    finally:
        if inhibit: inhibit.terminate()
        if ro: subprocess.run(['mount', '-o', 'remount,rw', '/sys/firmware/efi/efivars'])
    return code

if __name__ == '__main__': sys.exit(main())
