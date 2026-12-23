#!/usr/bin/env python3
"""Choose what the next start of the board runs: the stock BIOS or coreboot. Run as root on the board.

  b550_boot.py status            what is armed, and what the last start left behind
  b550_boot.py check             next start: test the coreboot image in the chip, then boot stock as usual
  b550_boot.py once [seabios]    next start: coreboot, one time only (seabios: with SeaBIOS instead of UEFI)
  b550_boot.py once groups=HEX   the same, with these groups of F20c settings instead of the image's own choice. Add up:
                                 1 data fabric ports, 2 credits, 4 PCIe root complex, 8 link settings, 10 chipset link at
                                 Gen3, 20 I/O memory unit, 40 USB signals, 80 CPU power management. The careful
                                 image uses 80, the fast one all of them (ff).
  b550_boot.py always            every start: coreboot, until 3 starts in a row were not confirmed
  b550_boot.py stock-first       stock once, then as "always" (after a power loss: stock sets up the fans)
  b550_boot.py confirm           this start went well: give coreboot its 3 tries back
  b550_boot.py off               every start: stock
  b550_boot.py mark              before anything is installed: leave test values in the CMOS, then restart
  b550_boot.py markcheck         after that restart: did the stock BIOS leave them alone?

It touches only CMOS bank 1 through ports 0x72/0x73, bytes 0xe3-0xe7, 0xee and 0xef. The chip is not touched.
Clearing the CMOS, or any value that does not fit, means stock. So does the reset button after "once".
"""
import os, re, sys
MAGIC, MODE, INV, TRIES, RESULT, PAYLOAD, GROUPS = 0xe3, 0xe4, 0xe5, 0xe6, 0xe7, 0xee, 0xef
CHECK, ONCE, ALWAYS, STOCK_FIRST, ARMED = 1, 2, 3, 4, 0x5c
RESULTS = {0xa1: 'the header in the chip is missing or bad, stock was started', 0xa2: 'the image in the chip is damaged, stock was started',
           0xa3: 'the image in the chip is good (check only)', 0xa4: 'the copy in memory was damaged, stock was started',
           0xa5: 'coreboot was started'}
MODES = {CHECK: 'check the image, then stock', ONCE: 'coreboot once', ALWAYS: 'coreboot', STOCK_FIRST: 'stock once, then coreboot'}
MARK = {0xe3: 0x31, 0xe4: 0x96, 0xe5: 0x0f, 0xe6: 0xc3, 0xe7: 0x5a, 0xee: 0xa7}
FILE = os.environ.get('B550_CMOS_FILE')		# tests: a 256 byte file instead of the ports

class Cmos:
    def __init__(self):
        if FILE: self.f = None; self.d = bytearray(open(FILE, 'rb').read()); assert len(self.d) == 256
        else: self.f = os.open('/dev/port', os.O_RDWR)
    def rd(self, i):
        if self.f is None: return self.d[i]
        os.pwrite(self.f, bytes([i]), 0x72); return os.pread(self.f, 1, 0x73)[0]
    def wr(self, i, v):
        assert MAGIC <= i <= RESULT or i in (PAYLOAD, GROUPS)
        if self.f is None: self.d[i] = v; open(FILE, 'wb').write(self.d); return
        os.pwrite(self.f, bytes([i]), 0x72); os.pwrite(self.f, bytes([v]), 0x73)

def armed(c):
    m = c.rd(MODE)
    return m if c.rd(MAGIC) == ARMED and m ^ c.rd(INV) == 0xff and m in MODES else 0

def disarm(c):
    for i in (MAGIC, MODE, INV, TRIES): c.wr(i, 0)
    return armed(c) == 0

def arm(c, mode, seabios=False, groups=None):
    if not disarm(c): return False
    want = {RESULT: 0, GROUPS: groups or 0, PAYLOAD: ord('S') if seabios else 0 if groups is None else ord('G'), TRIES: 3, INV: mode ^ 0xff, MODE: mode, MAGIC: ARMED}
    for i, v in want.items(): c.wr(i, v)	# the magic goes last: half of this means stock
    if all(c.rd(i) == v for i, v in want.items()): return True
    disarm(c); return False

def right_board():
    try: return open('/sys/class/dmi/id/board_name').read().strip() == 'B550 AORUS ELITE V2'
    except OSError: return False

def running():
    try: return open('/sys/class/dmi/id/bios_vendor').read().strip()
    except OSError: return '?'

def main():
    a = sys.argv[1:]
    if not a or a[0] not in ('status', 'check', 'once', 'always', 'stock-first', 'confirm', 'off', 'mark', 'markcheck') \
       or len(a) > 2 or (a[1:] and (a[0] != 'once' or not re.fullmatch('seabios|groups=[0-9a-f]?[0-9a-f]', a[1]))): sys.exit(__doc__)
    if not FILE and os.geteuid(): sys.exit('run this as root')
    if not FILE and not right_board(): sys.exit('this is not the B550 AORUS ELITE V2: nothing was read or written')
    c, cmd, sea = Cmos(), a[0], a[1:] == ['seabios']; groups = int(a[1][7:], 16) if a[1:] and not sea else None
    if cmd in ('check', 'once', 'always', 'stock-first'):
        m = {'check': CHECK, 'once': ONCE, 'always': ALWAYS, 'stock-first': STOCK_FIRST}[cmd]
        if not arm(c, m, sea, groups): sys.exit('FAILED: the CMOS did not keep the values. Disarmed, the next start is stock.')
    elif cmd == 'off':
        if not disarm(c): sys.exit('FAILED: the CMOS did not take the values')
    elif cmd == 'confirm':
        if armed(c) != ALWAYS: print('nothing to confirm: "always" is not armed')
        else:
            c.wr(TRIES, 3)
            if c.rd(TRIES) != 3: sys.exit('FAILED: the CMOS did not take the value')
    elif cmd == 'mark':
        if armed(c): sys.exit('something is armed: run "off" first')
        print('before:', ' '.join(f'{i:02x}={c.rd(i):02x}' for i in MARK))
        for i, v in MARK.items(): c.wr(i, v)
        print('now:   ', ' '.join(f'{i:02x}={c.rd(i):02x}' for i in MARK))
        sys.exit(0 if all(c.rd(i) == v for i, v in MARK.items()) else 'FAILED: the CMOS did not take the values')
    elif cmd == 'markcheck':
        lost = [i for i, v in MARK.items() if c.rd(i) != v]
        print('found: ', ' '.join(f'{i:02x}={c.rd(i):02x}' for i in MARK))
        if lost: sys.exit('CHANGED by the restart: ' + ' '.join(f'{i:02x}' for i in lost) + '. The switch must not use these bytes.')
        for i in MARK: c.wr(i, 0)
        print('KEPT: the stock BIOS leaves the bytes of the boot switch alone. Test values removed.'); return
    m = armed(c)
    print('running now:  ', running())
    print('next start:   ', MODES.get(m, 'stock') + (f', {c.rd(TRIES)} tries left' if m == ALWAYS else '') + ({ord('S'): ', with SeaBIOS', ord('G'): f', F20c settings: groups {c.rd(GROUPS):02x}'}.get(c.rd(PAYLOAD), '') if m == ONCE else ''))
    print('last result:  ', RESULTS.get(c.rd(RESULT), 'none'))

if __name__ == '__main__': main()
