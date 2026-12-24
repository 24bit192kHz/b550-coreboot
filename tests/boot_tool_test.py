#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Test tools/b550_boot.py on a CMOS file, and let the boot switch in the final image (in the emulator) act on
what it wrote. The CMOS of this machine is not touched."""
import os, pathlib, re, shutil, subprocess, sys, tempfile
P = pathlib.Path(__file__).resolve().parent.parent; T = pathlib.Path(tempfile.mkdtemp(prefix='b550-boot-', dir='/dev/shm')); F = T/'cmos'; bad = 0
IMG = pathlib.Path(os.environ.get('B550_DUAL', P/'out/b550-dual-32M.rom'))
def t(n, ok, more=''):
    global bad; bad += not ok; print(('PASS  ' if ok else 'FAIL  ') + n + ('' if ok else ': ' + more))
def tool(*a):
    r = subprocess.run([sys.executable, P/'tools/b550_boot.py', *a], env=dict(os.environ, B550_CMOS_FILE=str(F)), capture_output=True, text=True); return r.returncode, r.stdout + r.stderr
def b(): c = F.read_bytes(); return c[0xe3:0xe8].hex() + c[0xee:0xef].hex()
def zero(): F.write_bytes(bytes(256))
def emu(secs='0.01'):
    start = F.read_bytes()
    for more in (1, 10, 100, 1000):                    # real seconds: on a busy PC the switch may not be through yet, then again with more time
        F.write_bytes(start)
        r = subprocess.run([P/'tools/venv/bin/python', P/'emu/emu.py', IMG, '--cmos', F, '--cmos-out', F, '--max-seconds', str(float(secs) * more)], capture_output=True, text=True)
        if 'stock BIOS takes over' in r.stdout or 'coreboot reset vector reached' in r.stdout: break
    return r.stdout + r.stderr
try:
    zero(); t('nothing armed', tool('status')[1].count('stock') == 1 and b() == '00' * 6)
    for a, want in ((['check'], '5c01fe030000'), (['once'], '5c02fd030000'), (['once', 'uefi'], '5c02fd030055'), (['once', 'menu'], '5c02fd03004d'), (['always'], '5c03fc030000'), (['stock-first'], '5c04fb030000')):
        r = tool(*a); t(' '.join(a), r[0] == 0 and b() == want, b() + r[1])
    r = tool('once', 'groups=2d'); t('once groups=2d', r[0] == 0 and b() == '5c02fd030047' and F.read_bytes()[0xef] == 0x2d and 'groups 2d' in r[1], b() + r[1])
    r = tool('once', 'groups=0'); t('once groups=0', r[0] == 0 and b() == '5c02fd030047' and F.read_bytes()[0xef] == 0, b() + r[1])
    r = tool('stock-first'); t('groups gone after the next command', b() == '5c04fb030000' and F.read_bytes()[0xef] == 0, b())
    for a in (['always', 'uefi'], ['once', 'grub'], ['always', 'menu'], ['always', 'groups=1'], ['once', 'groups=100'], ['once', 'groups='], ['once', 'groups=1', 'uefi'], ['check', 'x'], [], ['on']): t('refused: ' + ' '.join(a), tool(*a)[0] == 1 and b() == '5c04fb030000')
    r = tool('off'); t('off', r[0] == 0 and b()[:8] == '00' * 4 and 'next start:    stock' in r[1], r[1])
    zero(); r = tool('mark'); k = b(); t('mark arms nothing', r[0] == 0 and k == '31960fc35aa7' and 'stock' in tool('status')[1])
    t('markcheck: kept', tool('markcheck')[0] == 0 and b() == '00' * 6)
    tool('mark'); c = bytearray(F.read_bytes()); c[0xe5] = 0; F.write_bytes(c); r = tool('markcheck'); t('markcheck: a changed byte is found', r[0] == 1 and 'e5' in r[1])
    # the same bytes, read by the switch
    zero(); o = emu(); t('switch, nothing armed: stock', 'stock BIOS takes over' in o and b() == '00' * 6, o[-300:])
    tool('mark'); k = b(); o = emu(); t('switch, test values: stock, values untouched', 'stock BIOS takes over' in o and b() == k, o[-300:])
    zero(); tool('check'); o = emu(); t('switch, check: image good, stock, disarmed', 'stock BIOS takes over' in o and b()[2:6] == '0000' and b()[8:10] == 'a3' and 'image in the chip is good' in tool('status')[1], b() + o[-300:])
    tool('once'); o = emu(); t('switch, once: coreboot, disarmed', 'stock BIOS takes over' not in o and b()[2:6] == '0000' and b()[8:10] == 'a5', b() + o[-300:])
    o = emu(); t('the start after it: stock', 'stock BIOS takes over' in o, o[-300:])
    tool('always'); got = []
    for i in range(4): got.append('S' if 'stock BIOS takes over' in emu() else 'c')
    t('switch, always, never confirmed: three times coreboot, then stock', ''.join(got) == 'cccS', ''.join(got) + b())
    tool('always'); emu(); emu(); r = tool('confirm'); t('confirm gives three tries again', b()[6:8] == '03' and '3 tries' in r[1], r[1])
    tool('stock-first'); got = ['S' if 'stock BIOS takes over' in emu() else 'c' for i in range(2)]; t('switch, stock-first: stock, then coreboot', got == ['S', 'c'], str(got))
    r = subprocess.run([sys.executable, P/'tools/read_crumbs.py', F], capture_output=True, text=True); t('read_crumbs shows the switch', 'coreboot, 2 tries left; last result a5' in r.stdout, r.stdout)
finally: shutil.rmtree(T)
print('SOME FAILED' if bad else 'ALL PASS'); sys.exit(bool(bad))
