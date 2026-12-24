#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""
Run a built 32 MiB image from the reset vector against a model of this board.

The model is built from the live board's read-only dumps in baseline/: CPUID, MSRs, the
PCI config space of every device, and the saved training result (APOB). The flash is a
MX25U25643G model: it enforces WREN, page wrap, AND semantics, and records every write.
Not modelled: real DRAM training, PSP/SMU behaviour beyond "accepted", link training, and
SMI delivery (the SMM handler never runs). (--cpus 1 hides the other threads.)

The model starts warm: PCI config space and a few FCH registers hold the values the vendor
firmware left on the live board. A register that coreboot forgets to set therefore looks
right here. --cold-fch starts the FCH registers at zero instead. SMN registers nobody has a
value for read as zero; --unknown changes that (saved live values, all ones, or random).

An image with the boot switch (tools/make_dual.py) starts in the stock BIOS's reset segment, as
the PSP starts it. --arm sets the CMOS bytes that send it to coreboot; without them the run ends
where the stock code would go on, because the stock BIOS itself is not modelled here.
The UEFI payload runs until it reports that there is nothing to boot, GRUB and SeaBIOS too (dual image: GRUB is the default, --payload U the UEFI).

  emu.py IMAGE [--max-seconds N] [--log FILE] [--cmos-e3 HEX] [--arm MODE] [--payload U|M]
"""
import argparse, bisect, collections, ctypes, pathlib, re, struct, sys, time, os, mmap, zlib, hashlib, threading
from unicorn import *
from unicorn.x86_const import *

P = pathlib.Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument('image'); ap.add_argument('--max-seconds', type=float, default=110)
ap.add_argument('--log'); ap.add_argument('--trace', default='')
ap.add_argument('--cmos-e3', type=lambda x: int(x, 16))
ap.add_argument('--handoff', help='stop at the jump to the payload and save the machine here for tests/board_kvm.c')
ap.add_argument('--profile', help='write a timeline of program counters here')
ap.add_argument('--arm', type=int, help='boot switch mode, see hook/hook.S'); ap.add_argument('--payload', default='')
ap.add_argument('--cmos', help='256-byte CMOS file')
ap.add_argument('--cmos-out', help='save the CMOS here at the end, for the next boot')
ap.add_argument('--unknown', default='zero', help='SMN registers without a model: zero, live, ones or rndN')
ap.add_argument('--cold-fch', action='store_true', help='FCH registers start at zero, not at the live values')
ap.add_argument('--cpus', type=int, default=32, help='threads to model, 1 to 32')
ap.add_argument('--ucode', default='chip,twin,first', help='what makes the CPU refuse a microcode load, see wrmsr()')
ap.add_argument('--watch-rom', action='store_true', help='report every read of the flash chip window while the chip is programming (slow)')
ap.add_argument('--ram', help='save RAM bf000000-c0000000 and the F segment here')
ap.add_argument('--fault', default='', help='smu-dead, smu-reject, dxio-stuck, nolink, noapob, logfull, spi-dead, usbfw, ucode-once and ucode-dead (the CPU refuses the first or every microcode load of a core other than CPU 0), notemp (with --cold-fch: the CPU sensor never answers), usbdead (the USB controller is never ready), nowatch (no start watch controller); ramwrite = change the RAM voltage, to test the tests')
A = ap.parse_args()
img = bytearray(pathlib.Path(A.image).read_bytes()); assert len(img) == 32 << 20
UP = 16 << 20
M32 = 0xffffffff

log = collections.OrderedDict()
def note(kind, msg):
    k = (kind, msg); log[k] = log.get(k, 0) + 1
    if (log[k] == 1 or 'SMN' in VERBOSE) and kind in VERBOSE: print(f'[{kind}] {msg}')
VERBOSE = {'RESET', 'FLASH', 'FAULT', 'STOP', 'SWITCH', 'STATE', 'UEFI', 'CMOSW', 'SMBUSW', 'FANW', 'VRMW'} | set(filter(None, A.trace.split(',')))

# ---------------------------------------------------------------- flash chip
class Flash:
    def __init__(s, d):
        s.d, s.wel, s.busy, s.writes, s.bad = d, False, 0, [], []
        s.addr4 = False
    def xfer(s, op, tx, nrx):
        rd4 = {0x13: 0, 0x0c: 1}; rd3 = {0x03: 0, 0x0b: 1}
        if op == 0x05:
            v = 0x40 | (2 if s.wel else 0) | (1 if s.busy else 0)
            if s.busy: s.busy -= 1
            return bytes([v]) * nrx
        if op == 0x15: return bytes([0x00]) * nrx
        if op == 0x35: return bytes([0x00]) * nrx
        if op == 0x9f: return (bytes([0xc2, 0x25, 0x39]) * 8)[:nrx]
        if op in rd4: a = int.from_bytes(tx[:4], 'big'); return (bytes(s.d[a:a+nrx]) + b'\xff'*nrx)[:nrx]
        if op in rd3: a = int.from_bytes(tx[:3], 'big'); return bytes(s.d[a:a+nrx])
        if op == 0x5a: note('SPI', 'SFDP read'); return b'\xff' * nrx
        if op == 0x06: s.wel = not s.busy; return b''
        if op == 0x04: s.wel = False; return b''
        if op in (0x12, 0x02):
            n = 4 if op == 0x12 else 3
            a, data = int.from_bytes(tx[:n], 'big'), tx[n:]
            if not s.wel or s.busy: s.bad.append(f'program {a:#x} without WREN'); note('FLASH', s.bad[-1]); return b''
            page = a & ~0xff
            for i, b in enumerate(data):
                t = page | ((a + i) & 0xff)
                if a + i != t: s.bad.append(f'page wrap at {a:#x}')
                if b & ~s.d[t]: s.bad.append(f'program over non-erased byte {t:#x}')
                s.d[t] &= b
                if t >= UP: uc.mem_write(0xff000000 + t - UP, bytes([s.d[t]]))
            s.writes.append((a, len(data))); s.wel = False; s.busy = 2
            return b''
        if op in (0x20, 0x21, 0x52, 0x5c, 0xd8, 0xdc, 0x60, 0xc7, 0x01, 0xb7, 0xc5, 0x11, 0x31):
            s.bad.append(f'opcode {op:#x} tx {tx.hex()}'); note('FLASH', f'DANGEROUS opcode {op:#x} tx {tx.hex()}')
            s.wel = False; return b''
        note('SPI', f'unknown opcode {op:#x}'); return b'\xff' * nrx
DUAL = img[0x1f10000:0x1f10008] == b'B550CB01'
LOG = (0xa10000, 0xa90000) if DUAL else (0x1a41000, 0x1ac0000)
if A.fault == 'logfull': img[LOG[0]:LOG[1]] = bytes(LOG[1] - LOG[0])
flash = Flash(img)

# ---------------------------------------------------------------- time
class Clock:
    t = 0                                       # TSC ticks at 3.4 GHz
    def us(s): return s.t / 3400
clk = Clock()
# Firmware that only waits (reads the time and the same few registers again and again) gets longer time steps.
# Any access it has not just made ends that, so short timeouts are never cut.
recent, still = collections.deque(maxlen=8), [0]
def access(*k):
    if k not in recent: recent.append(k); still[0] = 0

# ---------------------------------------------------------------- PCI
class Dev:
    def __init__(s, bdf, cfg):
        s.live, s.name = bdf, '%02x:%02x.%x' % bdf
        s.c, s.kids = bytearray(cfg.ljust(4096, b'\0')), []
        s.bridge = (s.c[0xe] & 0x7f) == 1
        s.sizes, s.writes = {}, collections.OrderedDict()
        s.rebar, p = {}, 0x100                                    # control register offset -> BAR
        while p and not s.rebar:
            h = struct.unpack_from('<I', s.c, p)[0]
            if h & 0xffff == 0x15:
                for i in range(s.c[p+8] >> 5): s.rebar[p + 8 + 8*i] = 0x10 + 4 * (s.c[p + 8 + 8*i] & 7)
            p = h >> 20
    def reset(s):
        for o, bar in s.rebar.items():
            if bar in s.sizes: s.c[o+1] = s.c[o+1] & 0xc0 | s.sizes[bar][0].bit_length() - 21
        struct.pack_into('<H', s.c, 4, 0); s.c[0x3c] = 0
        for i in range(0x10, 0x18 if s.bridge else 0x28, 4):
            s.c[i:i+4] = struct.pack('<I', struct.unpack_from('<I', s.c, i)[0] & 0xf if i in s.sizes else 0)
        if s.bridge: s.c[0x18:0x34] = bytes([0,0,0,0, 1,1,0,0, 0,0,0,0, 1,0,1,0]) + bytes(12)
        else: s.c[0x30:0x34] = bytes(4)
    def rd(s, o, n): return int.from_bytes(s.c[o:o+n], 'little')
    def wr(s, o, n, v):
        if n == 4 or o >= 0x40: s.writes[(o, n)] = v
        if o & ~3 in s.rebar:                                     # only the size field can be written
            o4, bar = o & ~3, s.rebar[o & ~3]; new = v >> 8 & 0x3f
            if n == 4 and s.rd(o4 - 4, 4) >> 4 >> new & 1:
                s.c[o4+1] = s.c[o4+1] & 0xc0 | new; s.sizes[bar] = (1 << 20 + new, s.sizes[bar][1])
                s.c[bar:bar+4] = struct.pack('<I', s.sizes[bar][1])
            else: note('REBAR', f'{s.name}: size {new} written to BAR {(bar - 0x10) // 4} is not supported')
            if (v ^ s.rd(o4, 4)) & 0xffffc0ff: note('REBAR', f'{s.name}: {v:#x} written over read-only bits')
            return
        for i in range(n):
            a, b = o + i, v >> 8*i & 0xff
            if a < 4 or 8 <= a < 0xc or a in (0xe, 0x34) or 0x2c <= a < 0x30 and not s.bridge: continue
            base = a & ~3
            if 0x10 <= a < (0x18 if s.bridge else 0x28) or base == (0x38 if s.bridge else 0x30):
                if base in s.sizes:
                    size, flags = s.sizes[base]
                    cur = bytearray(s.c[base:base+4]); cur[a-base] = b
                    val = int.from_bytes(cur, 'little') & ~(size-1 & M32) & M32
                    s.c[base:base+4] = struct.pack('<I', val | flags)
                elif base - 4 in s.sizes and s.sizes[base-4][1] & 4:
                    hi = ~(s.sizes[base-4][0] - 1) >> 32 & M32
                    cur = bytearray(s.c[base:base+4]); cur[a-base] = b
                    s.c[base:base+4] = struct.pack('<I', int.from_bytes(cur, 'little') & hi)
                continue
            if a in (6, 7): continue
            if s.bridge and a in (0x1c, 0x1d, 0x20, 0x22, 0x24, 0x26): b = b & 0xf0 | s.c[a] & 0xf   # type bits, read-only
            s.c[a] = b

def load_pci():
    devs, cur = {}, None
    for l in (P/'baseline/lspci-xxxx.txt').read_text().splitlines():
        m = re.match(r'^(?:0000:)?([0-9a-f]{2}):([0-9a-f]{2})\.([0-7]) ', l)
        if m: cur = tuple(int(x, 16) for x in m.groups()); devs[cur] = bytearray(); continue
        m = re.match(r'^([0-9a-f]{2,3}): ((?:[0-9a-f]{2} ?){16})', l)
        if m and cur: devs[cur] += bytes.fromhex(m[2])
    out = {b: Dev(b, c) for b, c in devs.items()}
    cur = None
    unit = {'': 1, 'K': 1<<10, 'M': 1<<20, 'G': 1<<30}
    for l in (P/'baseline/lspci-vvv.txt').read_text().splitlines():
        m = re.match(r'^([0-9a-f]{2}):([0-9a-f]{2})\.([0-7]) ', l)
        if m: cur = tuple(int(x, 16) for x in m.groups()); continue
        m = re.match(r'\s+Region (\d): (Memory|I/O ports) at \S+ (?:\((\d+)-bit, (non-)?pref\S+\))?.*\[size=(\d+)([KMG]?)\]', l)
        if m:
            size = int(m[5]) * unit[m[6]]
            if size == 16 << 30: size = 256 << 20            # ReBAR comes up at 256 MiB
            fl = 1 if m[2] != 'Memory' else (4 if m[3] == '64' else 0) | (0 if m[4] else 8)
            out[cur].sizes[0x10 + 4*int(m[1])] = (size, fl)
        m = re.match(r'\s+Expansion ROM at .*\[size=(\d+)([KMG]?)\]', l)
        if m: out[cur].sizes[0x30] = (int(m[1]) * unit[m[2]], 0)
    for b, d in out.items():
        if b[0]:
            parent = [p for p in out.values() if p.bridge and p.c[0x19] == b[0]]
            (parent[0].kids).append(d)
    for d in out.values(): d.reset()
    if A.fault == 'nolink':
        for b in ((0,1,1),(0,1,2),(0,3,1)): out[b].c[0x58+0x12:0x58+0x14] = bytes(2); out[b].kids = []
    return out
pci = load_pci()
d18f0 = pci[(0, 0x18, 0)]
for i in range(16): d18f0.c[0x200+i*0x10:0x210+i*0x10] = bytes(16)   # MMIO windows: off after ABL
for i in range(8): d18f0.c[0xc0+i*8:0xc8+i*8] = bytes(8)             # I/O windows
d18f0.c[0xa0:0xa4] = struct.pack('<I', 0xff000043)                   # buses 00-ff after ABL; the stock BIOS narrows it to 00-08
gnb = pci[(0, 0, 0)]
gnb.c[0x90:0x94] = bytes(4)
xhci = pci[(2, 0, 0)]; xhci.c[0xe2:0xe4] = bytes(2); xhci.c[0xef] = 0; xhci.c[0xf0:0xf4] = bytes(4)   # no firmware yet

# The CPU's two SATA controllers. The stock BIOS hides their bridges (SMN 13e39404 and 13e39804 = 40007), so they are not
# in the saved lspci. Nobody sets them up under coreboot: the first access to their registers froze the board (start 6).
HIDE = {(0, 8, 2): 0x13e39404, (0, 8, 3): 0x13e39804}
for n_, b_ in enumerate(HIDE):
    br_ = Dev(b_, bytearray(pci[(0, 8, 1)].c)); br_.reset(); sa_ = Dev((9 + n_, 0, 0), bytearray(pci[(2, 0, 1)].c)); sa_.c[2:4] = b'\x01\x79'
    sa_.sizes[0x24] = (0x800, 0); sa_.reset(); br_.kids = [sa_]; pci[b_] = br_; pci[sa_.live] = sa_
def hidden(d): return any(smn.get(r, 0) & 4 and (d is pci[b] or d in pci[b].kids) for b, r in HIDE.items())
def route(bus, dv, fn):
    if bus == 0:
        d = pci.get((0, dv, fn)); return None if d and hidden(d) else d
    level = [d for b, d in pci.items() if b[0] == 0 and not hidden(d)]
    while True:
        br = next((d for d in level if d.bridge and d.c[0x19] and d.c[0x19] <= bus <= d.c[0x1a]), None)
        if not br: return None
        if br.c[0x19] == bus:
            if br.live == (2, 0, 2) and fn == 0 and (pt.regs.get(0x41b, 0) << 8 | pt.regs.get(0x41a, 0)) >> dv & 1: return None   # port switched off
            if br.live == (2, 0, 2) and not pt.regs.get(0x151, 6) & 4: return None                      # start 143: with this bit cleared all ports are gone
            if br.c[0x19] == 2 and (dv, fn) == (0, 1) and not pt.regs.get(0x151, 6) & 2: return None      # start 144: with this bit cleared the SATA controller is gone
            return next((k for k in br.kids if k.live[1:] == (dv, fn)), None)
        level = br.kids

# ---------------------------------------------------------------- SMN
class Unknown(dict):                              # SMN registers nobody has a value for
    def __missing__(s, a):
        v = 0
        if A.unknown == 'ones': v = M32
        elif A.unknown.startswith('rnd'): v = zlib.crc32(b'%s%08x' % (A.unknown.encode(), a))
        s[a] = v; return v
smn = Unknown(); smn_w = collections.OrderedDict(); smn_r = collections.OrderedDict()
smn[0x13e1007c] = 0x80001                        # where the FCH is (log of the board)
DXIO_DMA = 0x0a25f000
class Smu:
    MSG, RESP, ARG = 0x3b10530, 0x3b1057c, 0x3b109c4
    R_MSG, R_RESP, R_ARG = 0x3b10524, 0x3b10570, 0x3b10a40     # second mailbox: power limits
    def go2(s, msg):
        if A.fault == 'smu-dead': smn[s.R_RESP] = 0; return
        ok = msg in (0x53, 0x54, 0x55); note('SMU', f'second mailbox: message {msg:#x} [{smn[s.R_ARG]}]'); smn[s.R_RESP] = 1 if ok else 0xfe
    def __init__(s):
        smn[s.RESP] = 1; s.msgs = []; s.desc = b''; smn[s.R_RESP] = 1; s.offsets = {}
        # kind, state, argument: the order of the vendor's event loop, with this board's groups
        s.ev = [(2, 15, 0), (2, 5, 0), (4, 0, 2), (4, 1, 2), (2, 7, 0), (4, 0, 7), (4, 1, 7),
                (4, 0, 8), (4, 1, 8), (2, 8, 0), (2, 13, 0)]
    def go(s, msg):
        if A.fault == 'smu-dead': smn[s.RESP] = 0; return
        if A.fault == 'smu-reject' and msg == 8: smn[s.RESP] = 0xff; return
        if A.fault == 'dxio-stuck' and smn[s.ARG] == 9: s.ev = [(4, 1, 7)]
        a = [smn[s.ARG + 4*i] for i in range(6)]; s.msgs.append((msg, a))
        r = [0] * 6
        if msg == 8:
            c = a[0]; r[0] = 3
            if c == 0x13: r[1] = 0x301
            if c == 0x23 and a[5] == 3: s.desc = bytearray(uc.mem_read(a[2], a[3] * 4))
            if c == 0x307:                                # a reset event names the group of the description
                e = [s.desc[16 + 40*i:56 + 40*i] for i in range(struct.unpack_from('<H', s.desc, 12)[0])]
                g = {2: [x[5] for x in e if x[16] & 2], 7: [x[5] for x in e if x[2] == 0], 8: [x[5] for x in e if x[2] == 16]}
                s.ev = [(k, st, g[n][0]) if k == 4 and g.get(n) else (k, st, n) for k, st, n in s.ev]
            if c == 0x14:
                d = bytearray(s.desc or bytes(16))
                n = struct.unpack_from('<H', d, 12)[0]
                # MAC word: wrapper, port. Lanes 16-31 are wrapper 1, 0-7 port 1, 8-11 port 0.
                for i in range(n):
                    o = 16 + 40*i; first = d[o+2]
                    mac = 0x0001 if first >= 16 else (0x0100 if first == 0 else 0x0000)
                    struct.pack_into('<II', d, o + 24, mac, 14 << 8)
                uc.mem_write(a[2], bytes(d[:a[3]*4]))
            if c == 9 and s.ev:
                r[1], r[2], r[3] = s.ev.pop(0)
                s.last = r[1:3]
                if r[1:3] == [2, 13]: s.trained()
            if c == 0x308 and getattr(s, "last", 0) == [2, 8] and mm.get(0xfed8156a, 0) & 0xc0 != 0xc0:
                # starts 131, 132, 137: the firmware goes on to the chipset, which is still held in reset, and the data fabric gives up
                print("BOARD CRASH: GPIO 26 (PCIE_RST_L) still holds the chipset in reset when the training goes on", flush=True); os._exit(3)
            if c == 0x810: s.speed(a[3], a[2])
            note('DXIO', f'request {c:#x} {[hex(x) for x in a[1:]]} -> {[hex(x) for x in r]}')
        elif msg == 0x0d:
            name = b''.join(struct.pack('<4I', *host_leaf(0x80000002 + i)) for i in range(3))   # as CPUID reports it
            r[0] = struct.unpack_from('<I', name, 4*a[0])[0]
        else: note('SMU', f'message {msg:#x} {[hex(x) for x in a]}')
        if msg == 9: r[0], r[1] = 0x1000 + a[0], a[0]                       # some energy weights
        if msg == 5: s.table = a[0]
        if msg == 0x10: tables.append(bytes(uc.mem_read(s.table, a[0])))
        if msg == 0x17: r[0] = 1 << 16 | 0xffff << 2 | 3                    # CPPC revision 3
        if msg == 0x39: r[0] = 3401
        if msg == 0x3a: r[0] = 550
        if msg == 0x16: s.pcc = a[0]
        if msg == 0x35: s.offsets[a[0] >> 20] = a[0] & 0xffff
        if msg == 0x48: r[0] = s.offsets.get(a[0] >> 20, 0)
        for i in range(6): smn[s.ARG + 4*i] = r[i]
        smn[s.RESP] = 1
    # Engine 0 is the slot, 1 the M.2 socket, 2 the chipset. Speed limit in bits 4-7 of the link word, 0 = none.
    ports = ((0, 3, 1), (0, 1, 1), (0, 1, 2))
    def trained(s):
        for i, b in enumerate(s.ports):
            link = struct.unpack_from('<I', s.desc, 16 + 40*i + 16)[0]; top = link >> 4 & 0xf; c = pci[b].c
            if not c[0x6b] | c[0x6a]: continue                              # no link
            if top and not link & 2: c[0x64] = c[0x64] & 0xf0 | top         # the slots also advertise the limit
            if top: c[0x6a] = c[0x6a] & 0xf0 | min(top, c[0x6a] & 0xf)
    def speed(s, engine, gen):
        c = pci[s.ports[engine]].c; note('LINK', f'engine {engine}: Gen{c[0x6a] & 0xf} -> Gen{gen}'); c[0x6a] = c[0x6a] & 0xf0 | gen
    # what the 5950X of this board reports, cores 0-15
    best = [236, 231, 216, 221, 236, 226, 211, 206, 181, 191, 166, 201, 171, 186, 176, 196]
    def doorbell(s):
        for t in range(32):
            uc.mem_write(s.pcc + 8 + 0x100*t, struct.pack('<4I', s.best[t // 2], 111, 57, 19) + bytes(4) + struct.pack('<3I', 0, 19, s.best[t // 2]))
        uc.mem_write(s.pcc + 6, b'\1\0'); note('CPPC', f'doorbell, command {struct.unpack("<H", uc.mem_read(s.pcc + 4, 2))[0]}')
smu = None; tables = []
for i_, d_ in ((18, 0x39), (19, 0x41)): smn[0x13b10000 + (3 << 20) + 0xb8 + 4*i_] = d_   # 07.1 and 08.1, as read on a 5950X
LIVE_SMN = {}
if A.unknown == 'live':                           # values saved from the running vendor firmware
    LIVE_SMN = {int(l.split()[0], 16): int(l.split()[1], 16) for l in (P/'baseline/smn-live.txt').read_text().splitlines() if len(l.split()) == 2}
    for a_ in (0x30081018, 0x32081018): LIVE_SMN.pop(a_, None)   # thread enable: the result, not the start value
def smn_rd(a):
    if 'SMN' in VERBOSE: print(f'[SMN] R {a:08x}')
    a &= ~3
    if a not in smn and a in LIVE_SMN: smn[a] = LIVE_SMN[a]
    smn_r[a] = smn_r.get(a, 0) + 1
    if a == 0x3810570: return 0x80000000 | smn[a] & 0xff0000      # PSP mailbox: ready, status 0
    return smn[a]
def smn_wr(a, v):
    if 'SMN' in VERBOSE: print(f'[SMN] W {a:08x} {v:08x}')
    smn_w.setdefault(a, []).append(v); smn[a] = v
    if a == Smu.MSG: smu.go(v)
    if a == Smu.R_MSG: smu.go2(v)
    if a & ~0x02000000 == 0x30081018 and A.cpus > 1:
        ccd = a >> 25 & 1; scan(end - 0x400, end)
        for i in range(16):
            if v >> i & 1: release(16 * ccd + i)
smn_idx = {0xb8: 0, 0x60: 0}

def cfg_rd(bus, dv, fn, o, n):
    if (bus, dv, fn) == (0, 0, 0) and o & ~3 in (0xbc, 0x64):
        return smn_rd(smn_idx[(o & ~3) - 4]) >> 8*(o & 3) & (1 << 8*n) - 1
    d = route(bus, dv, fn)
    return d.rd(o, n) if d else (1 << 8*n) - 1
def cfg_wr(bus, dv, fn, o, n, v):
    if (bus, dv, fn) == (0, 0, 0):
        if o in smn_idx: smn_idx[o] = v; pci[(0,0,0)].c[o:o+4] = struct.pack('<I', v & M32); return
        if o in (0xbc, 0x64): smn_wr(smn_idx[o-4], v); return
    d = route(bus, dv, fn)
    if d: d.wr(o, n, v)

# ---------------------------------------------------------------- MMIO
mm = {}; mmio_w = collections.OrderedDict(); spi = bytearray(0x100); lapic = {}; ioapic = {}; ioidx = {}
spi[0:4] = bytes.fromhex('0000c04f')
live_gpio = {int(a): int(b, 16) for a, b in re.findall(r'^#(\d+)\s.*\|(0x[0-9a-f]+)\s*$', (P/'baseline/gpio.txt').read_text(), re.M)}
for g, v in live_gpio.items():
    mm_a = 0xfed81500 + 4*g
    for i in range(4): mm[mm_a+i] = v >> 8*i & 0xff
for i in range(4): mm[0xfed81568+i] = 0x00040000 >> 8*i & 0xff      # low when coreboot starts (log of start 133)
# FCH PM and MISC as the vendor firmware left them (baseline/fch-live.txt), unless --cold-fch
for a, v in {0xfed80298: 0x0fffffff, 0xfed80300: 0xe3070bf7, 0xfed80304: 0x10400, 0xfed80308: 0x21c0514, 0xfed80374: 0x19060517,
             0xfed803c0: 0x800, 0xfed803e8: 0x1000004, 0xfed803ec: 0x7f0b1615, 0xfed803f0: 0x739c,
             0xfed80e00: 0x1186ffff, 0xfed80e04: 0x100f0, 0xfed80e40: 0x1004044}.items():
    for i in range(4): mm[a+i] = 0 if A.cold_fch else v >> 8*i & 0xff
for a in range(0xfed81e40, 0xfed81e80, 2): mm[a+1] = 0x07 | 0x00      # AOAC: powered, ready

def bar_dev(a):
    for d in pci.values():
        for o, (size, fl) in d.sizes.items():
            if fl & 1 or o == 0x30 and not d.c[0x30] & 1: continue
            b = d.rd(o, 4) & ~0xf
            if fl & 4: b |= d.rd(o+4, 4) << 32
            if b and b <= a < b + size and d.c[4] & 2: return d, o, a - b
    return None
class Pt:                                         # B550 xHCI upload window
    last = lo = hi = 0; data = {}; regs = {0x5040: 0}; run = False
pt = Pt()
if A.cold_fch:                                    # a cold chipset shows all its ports, as in start 36
    for dv_ in (0, 2, 3, 9):
        k_ = Dev((3, dv_, 0), bytearray(pci[(3, 4, 0)].c)); k_.c[0x9a] &= ~0x40; k_.c[0x94] &= ~0x40; k_.c[0x93] &= ~0x20; k_.c[0x94] |= 0x40 if dv_ == 2 else 0; k_.reset(); pci[k_.live] = k_; pci[(2, 0, 2)].kids.append(k_)
else: pt.regs.update({0x41a: 0xef, 0x41b: 0x02, 0x151: 0x06})
# IOMMU registers. The feature word is the one in the vendor's saved IVRS table.
iommu = bytearray(0x80000); iommu[0x30:0x38] = (P/'baseline/acpi/IVRS').read_bytes()[0x90:0x98]
def iommu_at(a):
    c = pci[(0, 0, 2)].c; b = struct.unpack_from('<I', c, 0x44)[0]
    return a - (b & ~0x3fff) if b & 1 and (b & ~0x3fff) <= a < (b & ~0x3fff) + len(iommu) else None
# IT8688E: logical devices and environment controller. Fan values as the Linux driver shows them on the board;
# the chip's defaults after a power loss (--cold-fch): what a reset of the chip leaves, 0 where not known.
sioldn = {(7, 0x2a): 0x40} if A.cold_fch else {(4, 0x30): 1, (4, 0x60): 0x0a, (4, 0x61): 0x40, (4, 0x62): 0x0a, (4, 0x63): 0x30}
ecb = {b_: bytearray(256) for b_ in range(4)}; ec = ecb[0]      # register 6, bits 5-6: bank
if not A.cold_fch:
    for i_, (c_, b_) in enumerate(zip((0x15, 0x16, 0x17, 0x7f, 0xa7), (0x60, 0x68, 0x70, 0x78, 0xa0))):
        ec[c_] = (0xd0, 0xd0, 0xd0, 0xc0, 0xd0)[i_]; ec[b_:b_+4] = bytes((0, (20, 0, 20, 20, 0)[i_], (90, 0, 100, 60, 0)[i_], (118, 0, 105, 70, 0)[i_]))
    ec[0x14] = 0xc3; ec[0x13] = 0x77; ec[0x2b] = 45; ec[0x0f] = 0xf0; ec[0x1a] = 0x01
else: ec[0] = 0x18; ec[0x14] = 0x40
# The water pump (output 5) as measured on the board: turns with the chip's defaults, and in curve mode only with a CPU temperature
def pump_on(): return A.fault != 'nopump' and (ec[0xa7] == 0 or ec[0xa7] & 0xc0 == 0xc0 and 10 <= ec[0x2b] <= 110)
def ec_rd(r):
    b = ec_bank(r)
    if b == 0 and r in (0x82, 0x83): return (0x1f if r == 0x82 else 0x01) if pump_on() else 0xff
    return ecb[b][r]
def ec_bank(r): return 0 if r == 6 else ec[6] >> 5 & 3
def ec_wr(r, v):
    b = ec_bank(r); ecb[b][r] = v; note('FANW', f"{f'bank {b} ' if b else ''}{r:#x} = {v:#x}")
    if b == 0 and r == 0 and v & 0x80:             # chip reset: leaves the controls of outputs 4 and 5 and the temperature
        keep = {k: ec[k] for k in (0x7f, 0xa7, 0x2b)}
        for x in ecb.values(): x[:] = bytes(256)
        ec[0] = 0x18; ec[0x14] = 0x40
        for k, x in keep.items(): ec[k] = x
    if b == 0 and r == 0x9e and v == 0xc0: ec[0x2b] = 201        # stock's first sensor setup: no temperature until the polling runs
    # The CPU sensor answers once the chip polls register 1 at SB-TSI address 98/99, with the bus pins switched to it
    if b == 0 and r == 0x9e and v == 0xf3 and ec[0x99] == 0x99 and ec[0x9c] == 1 and not sioldn.get((7, 0x2a), 0) & 0x40 and A.fault != 'notemp': ec[0x2b] = 45
def ec_on(): return sioldn.get((4, 0x30), 0) & 1 and sioldn.get((4, 0x60)) == 0x0a and sioldn.get((4, 0x61)) == 0x40
nct3933 = {}                                       # DRAM voltage chip, SMBus address 0x15 (0x2a with the direction bit)
# CPU voltage controller, SMBus address 0x60: values of the running board, or with --cold-fch those after a power off
vrm = {p: {0x21: 0x384, 0x23: 0, 0x28: l, 0xf0: 0x3104, 0x98: 0x33} for p, l in ((0, 0x4e), (1, 0x7e))}; vrmint = {0xe0dd: 0xd9070784, 0xe992: 0, 0xe993: 0}
vrmint[0xea0b] = 0x00000008; vrmint[0xea] = 0xd0000008
if A.cold_fch: vrm[0].update({0x23: 9, 0x28: 0x82}); vrm[1][0x28] = 0xd2; vrmint.update({0xe0dd: 0xd90707c4, 0xe992: 0x4c801, 0xe993: 0x4c801, 0xea0b: 0x1c0b, 0xea: 0x800})   # as read after a power off, starts 46 and 50
vrmpage, vrmptr, i2q, i2rx, i2raw, i2ans = [0], [0], [], [], [0], []
# The same chip on I2C controller 2 (DesignWare), which shares its pins with the SMBus
def vrm_answer(q):                                 # bytes after a repeated start
    if q == [0xc5]: return list(vrmint.get(vrmptr[0], 0).to_bytes(4, 'little'))
    if len(q) == 1: return [vrmpage[0]] if q[0] == 0 else list(vrm[vrmpage[0]].get(q[0], 0xffff).to_bytes(2, 'little'))
    return []
def vrm_write(q):
    if len(q) == 3 and q[0] == 0xc7: vrmptr[0] = q[1] | q[2] << 8
    elif len(q) == 5 and q[0] == 0xc5: vrmint[vrmptr[0]] = int.from_bytes(bytes(q[1:]), 'little') & (0xffff if vrmptr[0] == 0xea0b else M32); note('VRMW', f'internal {vrmptr[0]:#x} = {vrmint[vrmptr[0]]:#x}')
    elif len(q) == 2 and q[0] == 0: vrmpage[0] = q[1]
    elif len(q) == 3 and q[0] in (0x23, 0x28, 0xf0): vrm[vrmpage[0]][q[0]] = q[1] | q[2] << 8; note('VRMW', f'page {vrmpage[0]} register {q[0]:#x} = {q[1] | q[2] << 8:#x}')
    else: note('VRMW', f'UNKNOWN {bytes(q).hex()}')
def i2c2_cmd(v):
    ok = mm.get(0xfed80d71, 0) & 3 == 1 and mm.get(0xfed80d72, 0) & 3 == 1 and mm.get(0xfedc4004, 0) & 0x3ff == 0x60 and mm.get(0xfedc406c, 0) & 1 and mm.get(0xfedc4000, 0) == 0x63 and A.fault != 'novrm'
    if not ok: i2raw[0] |= 0x40; note('VRM', 'I2C2 aborts'); return
    if v & 0x100:
        if i2q: i2ans[:] = vrm_answer(i2q); i2q.clear()
        i2rx.append(i2ans.pop(0) if i2ans else 0xff)
    else: i2q.append(v & 0xff)
    if v & 0x200:
        if i2q: vrm_write(i2q)
        i2q.clear(); i2raw[0] |= 0x200
def i2c2_rd(a):
    o = a & 0xff
    if o == 0x10: return i2rx.pop(0) if i2rx else 0
    if o == 0x34: return i2raw[0]
    if o == 0x40: i2raw[0] = 0; return 0
    if o == 0x54: i2raw[0] &= ~0x40; return 0
    if o == 0x60: i2raw[0] &= ~0x200; return 0
    if o == 0x70: return 6 | (8 if i2rx else 0)
    if o == 0x9c: return mm.get(0xfedc406c, 0) & 1
    if o == 0xfc: return 0x44570140
    return sum(mm.get(a+i, 0) << 8*i for i in range(4))
# IT5702, the start watch, SMBus address 0x68 (as in the recorded stock start): a restart through the stock BIOS leaves 10 in register 0f, it wants 90 there
itwatch = {0x0d: 0, 0x0e: 0, 0x0f: 0x10}; smblk, smpos = [], [0]
def smbus_go():
    r, dev, proto = mm.get(0xfed80a03, 0), mm.get(0xfed80a04, 0), mm[0xfed80a02] >> 2 & 7
    if dev >> 1 == 0x68 and mm.get(0xfed80a0e, 0) == 0xa0 and A.fault != 'nowatch' and (proto == 2 or (proto, r, dev & 1) == (5, 0x10, 1)):
        if proto == 5: smblk[:] = bytes.fromhex('3ca5c35a'); smpos[0] = 0; mm[0xfed80a05] = 4
        elif dev & 1: mm[0xfed80a05] = itwatch.get(r, 0)
        else: itwatch[r] = mm.get(0xfed80a05, 0); note('WATCHW', f'register {r:#x} = {itwatch[r]:#x}')
        mm[0xfed80a00] = 2; return
    if dev >> 1 == 0x60 and proto in (2, 3) and A.fault != 'novrm':
        if dev & 1: x = vrmpage[0] if r == 0 else vrm[vrmpage[0]].get(r, 0); mm[0xfed80a05], mm[0xfed80a06] = x & 0xff, x >> 8
        elif r == 0: vrmpage[0] = mm.get(0xfed80a05, 0)
        else: vrm[vrmpage[0]][r] = mm.get(0xfed80a05, 0) | mm.get(0xfed80a06, 0) << 8; note('VRMW', f'page {vrmpage[0]} register {r:#x} = {vrm[vrmpage[0]][r]:#x}')
        mm[0xfed80a00] = 2; return
    if dev >> 1 != 0x15 or proto != 2: mm[0xfed80a00] = 4; note('SMBUS', f'no answer from {dev >> 1:#x}'); return
    if dev & 1: mm[0xfed80a05] = nct3933.get(r, 0); note('SMBUS', f'read {dev >> 1:#x} register {r} = {nct3933.get(r, 0):#x}')
    else: nct3933[r] = mm.get(0xfed80a05, 0); note('SMBUSW', f'WRITE {dev >> 1:#x} register {r} = {nct3933[r]:#x}')
    mm[0xfed80a00] = 2
def mmio_rd(a, n):
    clk.t += 1700; access('r', a)
    if 0xfd000000 <= a < 0xfe000000 and iommu_at(a) is not None: return int.from_bytes(iommu[iommu_at(a):iommu_at(a)+n], 'little')
    if 0xfec10000 <= a < 0xfec10100:
        o = a - 0xfec10000
        return int.from_bytes(spi[o:o+n], 'little')
    if 0xf8000000 <= a < 0xfc000000:
        x = a - 0xf8000000; return cfg_rd(x >> 20, x >> 15 & 31, x >> 12 & 7, x & 0xfff, n)
    if a & ~0xfff == 0xfee00000:
        o = a & 0xfff
        return {0x20: cur.id << 24, 0x30: 0x80050010, 0x400: 0x00040007}.get(o, cur.lapic.get(o, 0)) if o != 0x390 else 0
    if a & ~0xffe == 0xfec00000 or a & ~0xffe == 0xfec01000:
        b = a & ~0xfff
        if a & 0xf0 == 0x10: return ioapic.get((b, ioidx.get(b, 0)), 0x00178020 if ioidx.get(b, 0) == 1 else 0)
        return ioidx.get(b, 0)
    if 0xfed00000 <= a < 0xfed00400:
        o = a & 0x3ff
        return {0: 0x43538210, 4: 69841279, 0xf0: int(clk.us()*14.31818) & M32}.get(o, 0)
    # SMBus block data. As seen on the board: a read of the length through this window moves the index, and only a read of
    # the control register through its I/O port sets it back.
    if a == 0xfed80a05: smpos[0] += 1
    if a == 0xfed80a07: smpos[0] += 1; return smblk[smpos[0] - 1] if smpos[0] <= len(smblk) else 0
    if 0xfedc4000 <= a < 0xfedc4100: return i2c2_rd(a)
    if a in (0xfedc20fc, 0xfedc30fc, 0xfedc50fc): return 0x44570140              # the other I2C controllers: type register only
    if a >= 0xfed80000 and a < 0xfedf0000: return sum(mm.get(a+i, 0) << 8*i for i in range(n))
    h = bar_dev(a)
    if h:
        d, o, off = h
        if d.live in ((9, 0, 0), (10, 0, 0)): stop('THE BOARD FREEZES: access to the unused SATA controllers of the CPU'); return M32
        if d.live == (2, 0, 0):
            if off == 0: return 0x01100020
            if off == 0x3000: return pt.lo
            if off == 0x3001: return pt.hi
            if off == 0x3004: return pt.last
            if off == 0x24: return 0x800 if A.fault == 'usbdead' else 1
            if off == 0x3009: return 0x80 if A.fault == 'usbfw' else 0
            if off == 0x3008: return pt.regs.get(pt.hi << 8 | pt.lo, 0)
            return 0
        if d.live == (8, 0, 4): return hda_rd(off, n)
        if d.c[0xb] == 1 and d.c[0xa] == 8: return {0: 0x01033fff, 4: 0x20}.get(off, 0)   # not ready within 0.5 s (the real drive says 30 s)
        if d.c[0xb] == 0xc and d.c[0xa] == 3: return {0: 0x01100020, 4: 0x0a000820}.get(off, 0)
        note('BAR', f'read {d.name} +{off:#x}'); return 0
    note('MMIO?', f'read {a:#x} pc {uc.reg_read(UC_X86_REG_EIP):#x}')
    return (1 << 8*n) - 1
hda = {}
def hda_rd(o, n):
    if o == 0x08: return hda.get(8, 0)
    if o == 0x0e: return 1                        # codec 0 present
    if o == 0x68: return 2                        # immediate command done, result valid
    if o == 0x64: return 0x10ec0b00 if hda.get(0x60) == 0x000f0000 else 0x1458a0cf
    return hda.get(o, 0)
def smu_window(): return smn.get(0x13e102e8, 0) & 0xfff00001 == 0xfd000001
def address_check():
    """Every memory BAR in use: routed to PCI, inside the windows of its bridges, on top of nothing else."""
    df = [(struct.unpack_from('<III', d18f0.c, 0x200 + 16*i)) for i in range(8)]
    routed = [(b << 16, l << 16 | 0xffff) for b, l, c in df if c & 3 == 3]
    fixed = [(0xfec00000, M32, 'chipset'), (0, 0xbfffffff, 'RAM')]
    if smu_window(): fixed.append((0xfd000000, 0xfd0fffff, 'SMU window'))
    io = pci.get((0, 0, 2)); b = io.rd(0x44, 4) if io else 0
    if b & 1: fixed.append((b & ~0x7ffff, b | 0x7ffff, 'IOMMU'))
    bad, used = [], []
    def walk(devs, wins):
        for d in devs:
            for o, (size, fl) in d.sizes.items():
                rom = o == (0x38 if d.bridge else 0x30)
                if fl & 1 or not d.c[4] & 2 or rom and not d.c[o] & 1: continue
                a = d.rd(o, 4) & (0xfffff800 if rom else 0xfffffff0) | (d.rd(o + 4, 4) << 32 if fl & 4 and not rom else 0); z = a + size - 1; n = f'{d.name} BAR {o:#x} {a:x}-{z:x}'
                if not any(x <= a and z <= y for x, y in routed): bad.append(n + ' is not routed to PCI')
                if wins is not None and not any(x <= a and z <= y for x, y in wins): bad.append(n + ' is outside its bridge')
                bad.extend(f'{n} is on top of {w}' for x, y, w in fixed + used if a <= y and x <= z); used.append((a, z, n))
            if d.bridge and d.kids:
                m, p = d.rd(0x20, 4), d.rd(0x24, 4); w = []
                if d.c[4] & 2:
                    w = [((m & 0xfff0) << 16, m & 0xfff00000 | 0xfffff), ((p & 0xfff0) << 16 | d.rd(0x28, 4) << 32, p & 0xfff00000 | 0xfffff | d.rd(0x2c, 4) << 32)]
                walk([k for k in d.kids], w)
    kids = {id(k) for d in pci.values() for k in d.kids}
    walk([d for d in pci.values() if id(d) not in kids], None)
    for b in bad: print('[ADDR]', b)
    print(f'addresses: {len(used)} memory BARs in use, {len(bad)} problems, {len(routed)} routed windows, SMU window', 'open' if smu_window() else 'closed')
def mmio_wr(a, n, v):
    if a == 0xfd010540 and v & 1 and getattr(smu, 'pcc', 0):
        if smu_window(): smu.doorbell(); return
        note('CPPC', 'doorbell LOST: the SMU window is closed')
    clk.t += 1700; access('w', a, v)
    if 0xfd000000 <= a < 0xfe000000 and iommu_at(a) is not None:
        note('IOMMU', f'write +{iommu_at(a):#x} = {v:#x}'); iommu[iommu_at(a):iommu_at(a)+n] = v.to_bytes(n, 'little'); return
    if 0xfec10000 <= a < 0xfec10100:
        o = a - 0xfec10000; spi[o:o+n] = v.to_bytes(n, 'little')
        if o == 0x47 and v & 0x80 and A.fault == 'spi-dead': spi[0x4c:0x50] = b'\0\0\0\x80'; return
        if o == 0x47 and v & 0x80:
            t, r = spi[0x48], spi[0x4b]
            spi[0x80+t:0x80+t+r] = flash.xfer(spi[0x45], bytes(spi[0x80:0x80+t]), r)[:r]
            spi[0x47] &= 0x7f
        return
    if 0xf8000000 <= a < 0xfc000000:
        x = a - 0xf8000000; return cfg_wr(x >> 20, x >> 15 & 31, x >> 12 & 7, x & 0xfff, n, v)
    if a & ~0xfff == 0xfee00000:
        cur.lapic[a & 0xfff] = v
        if a & 0xfff == 0x300: note('IPI', f'thread {cur.id} sends {v:#x} to {cur.lapic.get(0x310, 0) >> 24:#x}')
        return
    if a & ~0xffe == 0xfec00000 or a & ~0xffe == 0xfec01000:
        b = a & ~0xfff
        if a & 0xf0 == 0x10: ioapic[(b, ioidx.get(b, 0))] = v
        else: ioidx[b] = v
        return
    if a >= 0xfed80000 and a < 0xfedf0000:
        mmio_w.setdefault((a, n), []).append(v)
        if a == 0xfed80a00: mm[a] = mm.get(a, 0) & ~v; return            # SMBus status: write 1 to clear
        for i in range(n): mm[a+i] = v >> 8*i & 0xff
        if a == 0xfed80a02 and v & 0x40: smbus_go()
        if a == 0xfedc4010: i2c2_cmd(v)
        if 0xfed80200 <= a < 0xfed80300 and a < 0xfed80284:  pass
        return
    h = bar_dev(a)
    if h:
        d, o, off = h
        if d.live == (2, 0, 0):
            if off == 0x3000:
                pt.lo = v & 0xff
                if n >= 2: pt.hi = v >> 8 & 0xff
            elif off == 0x3001: pt.hi = v & 0xff
            elif off == 0x3004: pt.last = v & 0xff; pt.regs[pt.hi << 8 | pt.lo] = v & 0xff
            elif off == 0x3010:
                o2 = d.rd(0xe2, 2); pt.data[o2] = v
                struct.pack_into('<H', d.c, 0xe2, o2 + 2 & 0xffff)
                if len(pt.data) == 0x6000 and A.fault != 'usbdead': d.c[0xf0:0xf4] = bytes.fromhex('aa55aa55')
            return
        if d.live == (8, 0, 4): hda[off] = v
        note('BAR', f'write {d.name} +{off:#x}'); return
    note('MMIO?', f'write {a:#x} = {v:#x} pc {uc.reg_read(UC_X86_REG_EIP):#x}')

# ---------------------------------------------------------------- port I/O
# Two separate banks: 0x70/0x71 is the clock and its RAM, 0x72/0x73 (cmos) belongs to the firmware.
# Bytes 00-0f of the latter as read under stock on 2026-12-22, XMP on; AMD's ABL uses 4 to 7 and d.
rtc = bytearray(128)
cmos = bytearray(pathlib.Path(A.cmos).read_bytes() if A.cmos else bytes.fromhex('000000280f005aa518d0b6bc00050f00') + bytes(240))
if A.cmos_e3 is not None: cmos[0xe3] = A.cmos_e3
if A.arm is not None: cmos[0xe3:0xe8] = bytes([0x5c, A.arm, 0xff - A.arm, 3, 0])
if A.payload: cmos[0xee] = ord(A.payload)
io = {'pm': 0, 'irq': 0, 'c70': 0, 'c72': 0, 'cf8': 0, 'sio': 0}; irqt = {}; posts = []; iow = collections.OrderedDict()
pmio_first = {}
class Done(Exception): pass
done = []
def stop(why): done.append(why); note('STOP', why); uc.emu_stop()
prof, prof_n, wait_ = [], [0], [0, 0]
def in_(u, port, n, _):
    clk.t += 3400; access('i', port)
    if A.profile and uefi and port == 0x408:
        prof_n[0] += 1
        if prof_n[0] % 400 == 0:                       # program counter and the callers' return addresses
            f_, st = u.reg_read(UC_X86_REG_EBP), [u.reg_read(UC_X86_REG_EIP)]
            while len(st) < 14 and 0x800000 < f_ < 0xc0000000:
                f_, r_ = struct.unpack('<QQ', u.mem_read(f_, 16)); st.append(r_)
            prof.append((clk.us(), st))
    f = (1 << 8*n) - 1
    if port == 0xcd7: return mm.get(0xfed80300 + io['pm'], 0)
    if port == 0xcd6: return io['pm']
    if port == 0xc01: return irqt.get(io['irq'], 0)
    if port in (0x71, 0x73):
        if port == 0x73: return cmos[io['c72']]
        i = io['c70'] & 0x7f
        return {0x0a: 0x26, 0x0b: 2, 0x0c: 0, 0x0d: 0x80}.get(i, rtc[i])
    if 0xcfc <= port < 0xd00:
        c = io['cf8']; return cfg_rd(c >> 16 & 0xff, c >> 11 & 31, c >> 8 & 7, (c & 0xfc) + (port - 0xcfc) | (c >> 16 & 0xf00), n) & f
    if port == 0xcf8: return io['cf8']
    if port == 0x408:
        if uefi:                                       # the UEFI payload only waits: the same code reads the timer again and again
            pc_ = u.reg_read(UC_X86_REG_EIP)
            if pc_ == wait_[0]: wait_[1] += 1
            else: wait_[:] = [pc_, 0]
            if wait_[1] > 64: clk.t += 3400 * 100
        return int(clk.us() * 3.579545) & M32
    if port == 0x400: return 0
    if port == 0x2f: return {0x20: 0x86, 0x21: 0x88}.get(io['sio'], sioldn.get((io.get('ldn', 0), io['sio']), 0))
    if port == 0xa46 and ec_on(): return ec_rd(io.get('ec', 0))
    if port == 0x61: return 0x20
    if port == 0xcf9: return 0
    if port in (0x64, 0x60): return 0xff if port == 0x60 else 0
    if port in (0x402,): return 0xe9
    if 0xb00 <= port < 0xb10:                          # SMBus, the same registers as at fed80a00
        if port == 0xb02: smpos[0] = 0
        if port == 0xb07: smpos[0] += 1; return smblk[smpos[0] - 1] if smpos[0] <= len(smblk) else 0
        return mm.get(0xfed80000 + port - 0x100, 0)
    if 0xb10 <= port < 0xb20: return 0
    note('IO?', f'in {port:#x}/{n} pc {u.reg_read(UC_X86_REG_EIP):#x}')
    return iow.get(port, [f])[-1] & f if port in iow else f
con = bytearray()
def out_(u, port, n, v, _):
    clk.t += 3400; access('o', port, v)
    if port == 0x80:
        posts.append(v); on_post(v & 0xff); return
    if port == 0xcd6: io['pm'] = v & 0xff; return
    if port == 0xcd7:
        mm[0xfed80300 + io['pm']] = v; mmio_w.setdefault((0xfed80300 + io['pm'], 1), []).append(v); return
    if port == 0xc00: io['irq'] = v; return
    if 0xb00 <= port < 0xb10: mmio_wr(0xfed80000 + port - 0x100, 1, v); return
    if port == 0xc01: irqt[io['irq']] = v; return
    if port == 0x70: io['c70'] = v; return
    if port == 0x72: io['c72'] = v; return
    if port in (0x71, 0x73):
        if port == 0x71: rtc[io['c70'] & 0x7f] = v; return
        i = io['c72']; cmos[i] = v; note('CMOSW', f'{i:#x} = {v:#x}') if i < 0xe0 and i != 0xd else None; return    # 0x0d: RAM training mark, coreboot confirms it
    if port == 0xcf8: io['cf8'] = v; return
    if 0xcfc <= port < 0xd00:
        c = io['cf8']; cfg_wr(c >> 16 & 0xff, c >> 11 & 31, c >> 8 & 7, (c & 0xfc) + (port - 0xcfc) | (c >> 16 & 0xf00), n, v); return
    if port == 0x2e: io['sio'] = v; return
    if port == 0x2f:
        if io['sio'] == 7: io['ldn'] = v
        elif io['sio'] >= 0x24: sioldn[io.get('ldn', 0), io['sio']] = v; note('SIOW', f"LDN {io.get('ldn', 0)} {io['sio']:#x} = {v:#x}")
        return
    if port == 0xa45: io['ec'] = v; return
    if port == 0xa46: ec_wr(io.get('ec', 0), v); return
    if port == 0xcf9:
        note('RESET', f'cf9 = {v:#x} after {clk.us()/1e6:.3f} s virtual, CF9 decode bit {mm.get(0xfed80300,0) >> 1 & 1}')
        if v & 4: stop('board reset through 0xcf9')
        return
    if port == 0xb2: note('SMI', f'command {v:#x}'); return
    if port == 0x402: con.append(v); return
    iow.setdefault(port, []).append(v)

# ---------------------------------------------------------------- MSR, TSC, CPUID
msr = {}; msr_w = collections.OrderedDict(); msr_unknown = set()
for l in (P/'baseline/msr-cpu0.txt').read_text().splitlines():
    a, v = l.split()
    if v != 'err': msr[int(a, 16)] = int(v, 16)
live_msr = dict(msr)
for a in list(range(0x200, 0x210)) + [0x250,0x258,0x259,0x268,0x269,0x26a,0x26b,0x26c,0x26d,0x26e,0x26f,0x2ff]: msr[a] = 0
msr[0xc0010058] = 0; msr[0xc0000080] = 0; msr[0x8b] = 0
msr[0xc0010010] = 0x40000 * 0 ; msr[0xc0010111] = 0x30000; msr[0xc0010112] = msr[0xc0010113] = 0; msr[0x1b] = 0xfee00900
class Cpu:
    def __init__(s, n, uc, regs):
        s.id, s.uc, s.msr, s.msr_w, s.lapic = n, uc, regs, {}, {}; s.state = 'reset'; s.pc = 0; s.slices = 0; s.sp = set(); s.err = ''; s.loading = 0
cpus = []; cur = None; RESET_MSR = None
host_cpu = {}                                      # APIC ID -> Linux CPU number
for blk in (P/'baseline/cpuinfo.txt').read_text().split('\n\n'):
    f = dict(re.findall(r'^(processor|apicid)\s*: (\d+)', blk, re.M))
    if f: host_cpu[int(f['apicid'])] = int(f['processor'])
def rdmsr(u, addr, size, _):
    msr = cur.msr
    e = u.reg_read(UC_X86_REG_ECX)
    if e == 0x10: v = clk.t
    else:
        if e not in msr: msr_unknown.add(e)
        v = msr.get(e, 0)
    u.reg_write(UC_X86_REG_EAX, v & M32); u.reg_write(UC_X86_REG_EDX, v >> 32); skip(u, addr)
def wrmsr(u, addr, size, _):
    msr, msr_w = cur.msr, cur.msr_w
    e = u.reg_read(UC_X86_REG_ECX); v = u.reg_read(UC_X86_REG_EDX) << 32 | u.reg_read(UC_X86_REG_EAX)
    if e == 0xc0010020 and len(cpus) > 1:
        # Microcode load. On the board (2026-12-22) 17 loads got a #GP in the first start and 8 worked; in the second start a lock kept the
        # threads apart, and the first load after the one of CPU 0 still got it. In both images the CPU read the patch straight from the flash
        # chip while the other threads wrote their log to that chip. What is refused here (--ucode, by default all):
        #   chip   the patch lies in the flash chip, and the chip was programming at some time during the load
        #   twin   both threads of a core load at the same time      } the stock BIOS never does these two,
        #   first  a load from the second thread of a core           } they are not known to fail
        # and always: a patch in RAM that is not the one of the image. A load takes LOAD_TURNS turns, or 10 ms if the clock runs fast.
        twin, pa, why = cpus[cur.id ^ 1], v & M32, ''
        if pa < 0xff000000 and hashlib.sha256(u.mem_read(pa, PATCH[0])).hexdigest() != PATCH[1]: why = f'no good patch at {pa:#x}'
        elif cur.id and (A.fault == 'ucode-dead' or A.fault == 'ucode-once' and cur.id not in {l[0] for l in loads}): why = 'injected'
        elif 'chip' in UCODE and pa >= 0xff000000 and flash.busy: why = 'the patch is in the flash chip, which is programming'
        elif 'twin' in UCODE and twin.loading: why = f'the other thread of the core (APIC {twin.id}) is loading'
        elif 'first' in UCODE and cur.id & 1: why = 'second thread of the core'
        loads.append([cur.id, pa, why])
        if why: gp(cur, addr, why); return
        msr_w.setdefault(e, []).append(v); msr[e] = v
        cur.loading = LOAD_TURNS; cur.load_end = clk.t + 34_000_000; cur.load_at = (addr, pa, len(flash.writes), loads[-1])
        if cur.id: u.emu_stop()                            # stays at the WRMSR until the load is over
        else:
            for _ in range(LOAD_TURNS): run_aps(31)
            ucode_done(cur)
        return
    msr_w.setdefault(e, []).append(v); msr[e] = v
    if e == 0xc0010020: msr[0x8b] = 0x0a201213
    if e == 0xc0010058: note('CPU', f'ECAM {v:#x}')
    skip(u, addr)
LOAD_TURNS = int(os.environ.get('LOAD_TURNS', 200)); UCODE = set(A.ucode.split(',')); loads = []
PATCH = 0x15c0, '72089265a025f253079dc1831d6c7b263f1bd20482b78ecb799b88a87569f6d0'      # cpu_microcode_a212.bin, level 0a201213
def ucode_done(c):
    addr, pa, n, rec = c.load_at; c.loading = 0
    if 'chip' in UCODE and pa >= 0xff000000 and len(flash.writes) != n: rec[2] = 'the flash chip was programmed during the load'; gp(c, addr, rec[2]); return
    for n in (c.id, c.id ^ 1): cpus[n].msr[0x8b] = 0x0a201213
    c.uc.reg_write(UC_X86_REG_EIP, addr + 2); c.pc = addr + 2
def gp(c, addr, why):                              # general protection fault through the IDT, flat 32-bit code
    u = c.uc; note('GP', f'thread {c.id} at {addr:#x}: {why}')
    idt, sp, fl = u.reg_read(UC_X86_REG_IDTR)[1], u.reg_read(UC_X86_REG_ESP) - 16, u.reg_read(UC_X86_REG_EFLAGS)
    lo, sel, _, hi = struct.unpack('<HHHH', u.mem_read(idt + 13 * 8, 8))
    u.mem_write(sp, struct.pack('<IIII', 0, addr, u.reg_read(UC_X86_REG_CS), fl | 0x10000))
    u.reg_write(UC_X86_REG_ESP, sp); u.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300); u.reg_write(UC_X86_REG_EIP, hi << 16 | lo); c.pc = hi << 16 | lo
def skip(u, addr): u.reg_write(UC_X86_REG_EIP, u.reg_read(UC_X86_REG_EIP) + 2)
hooked = set()
def scan(lo, hi):
    d = bytes(uc.mem_read(lo, hi - lo)); n = 0
    for op, f in ((b'\x0f\x32', rdmsr), (b'\x0f\x30', wrmsr), (b'\x0f\x31', on_tsc), (b'\xf3\x90', on_pause), (b'\x0f\x09', lambda u, a, s, _: skip(u, a))):
        i = d.find(op)
        while i >= 0:
            if (lo+i, op) not in hooked:
                hooked.add((lo+i, op)); [c.uc.hook_add(UC_HOOK_CODE, f, None, lo+i, lo+i) for c in cpus]; n += 1
            i = d.find(op, i+1)
    note('SCAN', f'{n} MSR/WBINVD sites in {lo:#x}-{hi:#x}')
def on_pause(u, addr, size, _):
    clk.t += 340; skip(u, addr)
    if cur.id: u.emu_stop()
    else: run_aps(4)
def on_tsc(u, addr, size, _):
    still[0] += 1; clk.t += 34000 * (1 if still[0] < 256 else 20)      # 10 us, 200 us after 2.5 ms of waiting
    u.reg_write(UC_X86_REG_EAX, clk.t & M32); u.reg_write(UC_X86_REG_EDX, clk.t >> 32); skip(u, addr)
    if cur.id: u.emu_stop()
    else: run_aps(1)
lib = ctypes.CDLL(str(P/'emu/cpuid.so'))
def host_leaf(a, c=0):
    o = (ctypes.c_uint * 4)(); lib.do_cpuid(a, c, o); return list(o)
leafs = {}
def real_cpuid(n, a, c):                           # ask the host thread that has this APIC ID
    if (n, a, c) not in leafs:
        old = os.sched_getaffinity(0); os.sched_setaffinity(0, {host_cpu[n]}); o = (ctypes.c_uint * 4)()
        lib.do_cpuid(a, c, o); os.sched_setaffinity(0, old); leafs[n, a, c] = list(o)
    return leafs[n, a, c]
ap_turn = 0
def run_aps(n):
    global ap_turn, cur
    ready = [c for c in cpus[1:] if c.state == 'run']
    for _ in range(min(n, len(ready))):
        c = ready[ap_turn % len(ready)]; ap_turn += 1; bsp, cur = cur, c
        if c.loading:
            c.loading -= 1
            if c.loading and (clk.t < c.load_end or c.loading > LOAD_TURNS - 2): cur = bsp; clk.t += 340; continue
            ucode_done(c)
        try:
            c.uc.emu_start(c.pc, 0xfffffffe); c.pc = c.uc.reg_read(UC_X86_REG_EIP); c.slices += 1; c.sp.add(c.uc.reg_read(UC_X86_REG_ESP))
            lin = c.pc + (c.uc.reg_read(UC_X86_REG_CS) << 4 if not c.uc.reg_read(UC_X86_REG_CR0) & 1 else 0)
            if c.state == 'run' and c.uc.mem_read(lin - 1, 1) == b'\xf4': c.state = 'halted'
        except UcError as e:
            c.state = 'fault'; c.err = f'{e} at {c.uc.reg_read(UC_X86_REG_EIP):#x}'; note('FAULT', f'thread {c.id}: {c.err}')
        cur = bsp
def release(n):                                    # a thread leaves reset where the first one did
    if n >= len(cpus) or cpus[n].state != 'reset': return
    c = cpus[n]; c.uc.context_restore(reset_ctx); c.pc = 0xfff0; c.state = 'run'
def on_cpuid(u, _):
    a, c = u.reg_read(UC_X86_REG_EAX), u.reg_read(UC_X86_REG_ECX); o = (ctypes.c_uint * 4)()
    if A.cpus > 1:
        for r, v in zip((UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_ECX, UC_X86_REG_EDX), real_cpuid(cur.id, a, c)): u.reg_write(r, v)
        return 1
    lib.do_cpuid(a, c, o); o = list(o)
    if a == 1: o[1] = o[1] & 0x0000ffff | 1 << 16; o[3] &= ~(1 << 28); o[2] &= ~(1 << 21)   # one thread, xAPIC
    if a == 0x80000008: o[2] &= ~0xff
    if a == 0x8000001e: o[0] = 0; o[1] = 0; o[2] = 0
    if a == 0xb: o = [0, 0, c, 0]
    for r, v in zip((UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_ECX, UC_X86_REG_EDX), o): u.reg_write(r, v)
    return 1

def on_sipi(u, a, s, _):
    if 0x30000 not in sipi_seen: sipi_seen.add(0x30000); scan(0x30000, 0x31000)
sipi_seen = set()
MARKS, uefi = 'Entry Dxe Timer Bds Console ReadyToBoot ExitBoot NoBoot'.split(), []
def handoff():
    o = pathlib.Path(A.handoff); o.mkdir(parents=True, exist_ok=True)
    with open(o/'ram.bin', 'wb') as f:                          # sparse: only pages with something in them
        zero = bytes(1 << 16)
        for a in range(0, TOM, 1 << 16):
            b = RAM[a:a + (1 << 16)]
            if b != zero: f.seek(a); f.write(b)
        f.truncate(TOM)
    (o/'rom.bin').write_bytes(ROM[:]); (o/'cmos.bin').write_bytes(bytes(cmos))
    r = lambda n: uc.reg_read(globals()['UC_X86_REG_' + n])
    op = bytes(uc.mem_read(r('EIP'), 2)); L = [f'reg eip {r("EIP") + (2 if op[0] == 0xe6 else 1):x}']
    L += [f'reg {n.lower()} {r(n):x}' for n in 'EAX EBX ECX EDX ESI EDI EBP ESP EFLAGS CR0 CR3 CR4 CS DS SS'.split()]
    for n in ('GDTR', 'IDTR'): t = r(n); L.append(f'reg {n.lower()} {t[1]:x} {t[2]:x}')
    for c in cpus: L += [f'msr {c.id} {a:x} {v:x}' for a, v in sorted(c.msr.items())]
    L += [f'mm {a:x} {v:x}' for a, v in sorted(mm.items())] + [f'pm {a:x} {v:x}' for a, v in sorted(irqt.items())]
    def bus(d):
        if d.live[0] == 0: return 0
        p = next(p for p in pci.values() if d in p.kids); return p.c[0x19]
    for d in (d for d in pci.values() if not hidden(d)):
        L.append('pci %x %x %x %d %s' % (bus(d), *d.live[1:], d.bridge, bytes(d.c).hex()))
        L += [f'bar {k:x} {n:x} {f:x}' for k, (n, f) in d.sizes.items()]
    if getattr(smu, 'pcc', 0) and smu_window(): L.append(f'pcc {smu.pcc:x}'); L += [f'cpc {t} {smu.best[t // 2]} 111 57 19' for t in range(32)]
    (o/'state.txt').write_text('\n'.join(L) + '\n')
def on_post(v):
    if A.fault == 'ramwrite':                              # what coreboot must never do; tests that it would be seen
        out_(uc, 0x72, 1, 4, 0); out_(uc, 0x73, 1, 0x3f, 0)
        for a, x in ((0xfed80a03, 1), (0xfed80a04, 0x2a), (0xfed80a05, 0x3f), (0xfed80a02, 0x48)): mmio_wr(a, 1, x)
        out_(uc, 0xa45, 1, 0x15, 0); out_(uc, 0xa46, 1, 0, 0)
        stop('RAM and fan settings written on purpose'); return
    if v == 0xf8 and A.handoff: handoff(); stop('handed over'); return
    if DUAL and 0xf8 in posts and 0xd0 <= v <= 0xd7: note('UEFI', f'mark {MARKS[v - 0xd0]} at {clk.us()/1e6:.2f} s'); uefi.append(v)
    if v == 0xd7 and DUAL and 0xf8 in posts: stop('UEFI reports: nothing to boot')
    if v == 0x13: scan(u32(), u32() + 0x180000)            # ramstage entry
def u32(): return uc.reg_read(UC_X86_REG_EIP) & ~0xfff

# ---------------------------------------------------------------- run
uc = Uc(UC_ARCH_X86, UC_MODE_32)
smu = Smu()
TOM = msr[0xc001001a]
RAM, ROM = mmap.mmap(-1, TOM), mmap.mmap(-1, UP); ROM[:] = bytes(img[UP:])
ptr = lambda m: ctypes.addressof(ctypes.c_char.from_buffer(m))
if A.cpus > 1:
    for c_ in (0, 1): smn[0x3008101c | c_ << 25] = 0x00010007; smn[0x30081024 | c_ << 25] = 0xff; smn[0x30081018 | c_ << 25] = 0
for n_ in range(A.cpus):
    u_c = uc if n_ == 0 else Uc(UC_ARCH_X86, UC_MODE_32)
    u_c.mem_map_ptr(0, TOM, UC_PROT_ALL, ptr(RAM)); u_c.mem_map_ptr(0xff000000, UP, UC_PROT_READ | UC_PROT_EXEC, ptr(ROM))
    u_c.mmio_map(TOM, 0xff000000 - TOM, lambda u, o, n, _: mmio_rd(TOM + o, n), None, lambda u, o, n, v, _: mmio_wr(TOM + o, n, v), None)
    cpus.append(Cpu(n_, u_c, msr if n_ == 0 else dict(msr)))
cpus[0].msr_w = msr_w; cpus[0].lapic = lapic; cpus[0].state = 'run'; cur = cpus[0]
# what the PSP does: copy BIOS entry 0x62 to its DRAM address, APOB to 0x0a200000
sys.path.insert(0, str(P/'tools'))
# and what ABL did before that with the memory settings: XMP only with its marker in CMOS (assumed register values)
xmp = cmos[6:8] == b'\x5a\xa5'; nct3933[1] = cmos[4] if xmp else 0
if A.unknown in ('zero', 'live'):
    for c_ in (0, 1): smn[0x50200 + (c_ << 20)] = 0x30 if xmp else 0x20; smn[0x50104 + (c_ << 20)] = 1 << 31; smn[0x50df4 + (c_ << 20)] = 0
u_ = img[UP:]
efs = 0x20000; bhd = struct.unpack_from('<I', u_, efs + 0x20)[0] & 0xffffff
def entries(d):
    n = struct.unpack_from('<I', u_, d + 8)[0]
    for i in range(n): yield struct.unpack_from('<BBBBIQQ', u_, d + 16 + 24*i)
rv = None
def walk(d, seen):
    global rv
    if d in seen: return
    seen.add(d)
    for t, reg, fl, sub, size, src, dst in entries(d):
        if t == 0x62: rv = (size, src & 0xffffff, dst, fl)
        if t in (0x70,): walk(src & 0xffffff, seen)
walk(bhd, set())
size, src, dst, fl = rv
note('PSP', f'BIOS image: flash {src:#x} size {size:#x} -> DRAM {dst:#x} flags {fl:#x}'); print(f'PSP loads {size:#x} bytes from upper+{src:#x} to {dst:#x}')
if fl & 8:                                         # compressed: 256-byte header with the length, zlib stream
    n_z = struct.unpack_from('<I', u_, src + 0x14)[0]; data = zlib.decompress(bytes(u_[src+0x100:src+0x100+n_z])); assert len(data) == size
    print(f'PSP unpacks {n_z:#x} bytes')
else: data = bytes(u_[src:src+size])
uc.mem_write(dst, data)
apob = (P/'dumps/factory-F20c-live.rom').read_bytes()[0x14a9000:0x14d1000]
i = apob.find(b'APOB'); uc.mem_write(0x0a200000, apob[i:i+0x40000] if i >= 0 and A.fault != 'noapob' else bytes(16)); print('APOB from saved training:', i >= 0)
# real-mode reset state: CS base = end of image - 64 KiB, IP = fff0
end = dst + size; base = end - 0x10000
boot = 0x1000
# a 16-bit code descriptor with that base, at selector f000 as after a real reset
gdt = struct.pack('<QQQ', 0, 0x00cf9a000000ffff, 0x00cf92000000ffff)
uc.mem_write(boot + 0x1000, gdt)
uc.mem_write(boot + 0x1000 + 0xf000, struct.pack('<Q', 0xffff | (base & 0xffffff) << 16 | 0x9a << 40 | (base >> 24) << 56))
uc.mem_write(boot + 0x180, struct.pack('<HI', 0xf007, boot + 0x1000))
uc.mem_write(base + 0x10, b'\x0f\x20\xc0\x66\x83\xe0\xfe\x0f\x22\xc0\xe9' + struct.pack('<H', 0xfff0 - 0x1d))   # leave protected mode, jump to IP fff0
code = (b'\x0f\x01\x15' + struct.pack('<I', boot + 0x180) + b'\x0f\x20\xc0\x0c\x01\x0f\x22\xc0' + b'\xea' + struct.pack('<IH', 0x10, 0xf000))
uc.mem_write(boot, code)
for c_ in cpus:
    for k, f in ((UC_X86_INS_IN, in_), (UC_X86_INS_OUT, out_)): c_.uc.hook_add(UC_HOOK_INSN, f, None, 1, 0, k)
    c_.uc.hook_add(UC_HOOK_INSN, on_cpuid, None, 1, 0, UC_X86_INS_CPUID)
def unmapped(u, acc, a, n, v, _):
    note('FAULT', f'access {acc} at {a:#x} size {n} value {v:#x} pc {u.reg_read(UC_X86_REG_EIP):#x}'); return False
for c_ in cpus: c_.uc.hook_add(UC_HOOK_MEM_INVALID, unmapped)
ints = collections.Counter()
def on_int(u, n, _):                              # software interrupts in real mode, through the IVT
    if u.reg_read(UC_X86_REG_CR0) & 1:
        note('FAULT', f'protected-mode exception {n} at {u.reg_read(UC_X86_REG_EIP):#x}'); u.emu_stop(); done.append('exception'); return
    ints[n] += 1
    ss, sp, cs = u.reg_read(UC_X86_REG_SS), u.reg_read(UC_X86_REG_ESP), u.reg_read(UC_X86_REG_CS)
    ip, fl = u.reg_read(UC_X86_REG_EIP), u.reg_read(UC_X86_REG_EFLAGS)
    sp2 = (sp & 0xffff) - 6 & 0xffff
    u.mem_write((ss << 4) + sp2, struct.pack('<HHH', ip & 0xffff, cs, fl & 0xffff))
    nip, ncs = struct.unpack('<HH', u.mem_read(n * 4, 4))
    u.reg_write(UC_X86_REG_ESP, sp & 0xffff0000 | sp2); u.reg_write(UC_X86_REG_EFLAGS, fl & ~0x300)
    u.reg_write(UC_X86_REG_CS, ncs); u.reg_write(UC_X86_REG_EIP, nip)
uc.hook_add(UC_HOOK_INTR, on_int)
def rom_read(u, _, a, n, v, d):
    if flash.busy or cur.id: note('ROMREAD', f'thread {cur.id} reads {a & ~0xfff:#x} of the flash window' + (' WHILE IT PROGRAMS' if flash.busy else '')); romreads[bool(flash.busy)] += 1
romreads = [0, 0]
if A.watch_rom:
    for c_ in cpus: c_.uc.hook_add(UC_HOOK_MEM_READ, rom_read, None, 0xff000000, 0xffffffff)
def romstage_entry(u, a, s, _): scan(0x0a280000, 0x0a290000)
if DUAL:
    scan(base + 0xa000, base + 0xb000)
    def stock_entry(u, a, s, _): stop('the stock BIOS takes over'); note('STATE', ' '.join(f'{k}={u.reg_read(globals()["UC_X86_REG_" + k]):x}' for k in 'EAX EBX ECX EDX ESI EDI ESP EBP CS DS CR0'.split()))
    def cb_reset(u, a, s, _):
        note('SWITCH', f'coreboot reset vector reached at {clk.us()/1e3:.3f} ms, CMOS e3-e7 {cmos[0xe3:0xe8].hex()}'); scan(0x0a270000, 0x0a280000)
    uc.hook_add(UC_HOOK_CODE, stock_entry, None, base + 0xe878, base + 0xe878)
    uc.hook_add(UC_HOOK_CODE, cb_reset, None, 0x0a27fff0, 0x0a27fff0)
else: scan(dst, end)
for c_ in cpus[1:]: c_.uc.hook_add(UC_HOOK_CODE, on_sipi, None, 0x30000, 0x30000)
uc.hook_add(UC_HOOK_CODE, romstage_entry, None, 0x0a280031, 0x0a280031)
def grub_watch():                                  # beside the CPU: stopping it every few seconds to look can break what it is doing
    while not done:
        time.sleep(1)
        if RAM.find(b'No GRUB menu found', 0xbf000000) >= 0: stop('GRUB is idle: no menu on any drive'); return
if DUAL and A.payload not in ('U', 'M') and not os.environ.get('GRUB_RESTART'): threading.Thread(target=grub_watch, daemon=True).start()
t0 = time.time(); idle = 0
try:
    uc.emu_start(boot, end - 16); reset_ctx = uc.context_save()      # at the reset vector, nothing executed yet
    assert uc.reg_read(UC_X86_REG_EIP) == 0xfff0, hex(uc.reg_read(UC_X86_REG_EIP))
    pc = 0xfff0
    while not done:
        left = A.max_seconds - (time.time() - t0)
        if left <= 0: stop('time budget reached'); break
        uc.emu_start(pc, 0xfffffffe, timeout=int(left * 1e6))
        pc = uc.reg_read(UC_X86_REG_EIP)
        if done: break
        if time.time() - t0 >= A.max_seconds: stop('time budget reached'); break
        lin = pc + (uc.reg_read(UC_X86_REG_CS) << 4 if not uc.reg_read(UC_X86_REG_CR0) & 1 else 0)
        op = bytes(uc.mem_read(lin - 1, 2))
        if op[0] == 0xf4 and not uc.reg_read(UC_X86_REG_CR0) & 1 and uc.reg_read(UC_X86_REG_EFLAGS) & 0x200:
            idle += 1                              # SeaBIOS waiting for the timer
            if idle % 500 == 0 and RAM.find(b'No bootable device.', 0xbf000000) >= 0:
                stop('SeaBIOS is idle: no bootable device'); break
            clk.t += 3400 * 55000; on_int(uc, 8, None); pc = uc.reg_read(UC_X86_REG_EIP); continue
        stop(f'CPU halted at {pc:#x} (bytes {op.hex()}) last POST {posts[-1] if posts else 0:#x}')
except UcError as e:
    pc = uc.reg_read(UC_X86_REG_EIP); note('FAULT', f'{e} pc {pc:#x}')
print(f'ran {time.time()-t0:.1f} s, {clk.us()/1e6:.2f} s virtual; POST codes: ' + ' '.join(f'{x:02x}' for x in posts[:400] if not A.image.count("probe") or 1)[:900])

# ---------------------------------------------------------------- report
regs = {n: uc.reg_read(globals()['UC_X86_REG_' + n]) for n in 'EAX EBX ECX EDX ESI EDI EBP ESP EIP CS DS ES SS CR0 CR3 EFLAGS'.split()}
print('CPU:', ' '.join(f'{k}={v:x}' for k, v in regs.items()))
try:
    from capstone import *
    lin = regs['EIP'] + (regs['CS'] << 4 if not regs['CR0'] & 1 else 0)
    print('code bytes', uc.mem_read(lin, 16).hex(), 'at', hex(lin))
except UcError as e: print(e)
# CBMEM console: SeaBIOS and coreboot both log there
ram = bytes(uc.mem_read(0xbf000000, 0x1000000)); k = ram.find(b'SeaBIOS (version'); t2 = ''
if k >= 0:
    e2 = ram.find(b'\0', k); t2 = ram[k:e2].decode('latin1')
    if A.log: pathlib.Path(A.log).with_name('seabios.txt').write_text(t2)
    if A.ram: pathlib.Path(A.ram).write_bytes(bytes(uc.mem_read(0xf0000, 0x10000)) + ram)
m_ = ram.find(b'Jumping to boot code')                  # the payload logs behind coreboot in the CBMEM console
if m_ >= 0 and uefi:
    t3 = ram[m_:ram.find(b'\0', m_)].decode('latin1'); print('UEFI console:', len(t3), 'bytes'); print(t3[-3000:])
    if A.log: pathlib.Path(A.log).with_suffix('.uefi').write_text(t3)
if A.profile:
    import pickle; pickle.dump((prof, bytes(RAM[0x4000000:0xc0000000]) if 0 else bytes(RAM[0x800000:0xc000000])), open(A.profile, 'wb'))
if A.cmos_out: pathlib.Path(A.cmos_out).write_bytes(bytes(cmos))
print('CMOS e8-ff:', cmos[0xe8:].hex(' '))
print('interrupts', dict(ints)); print('SeaBIOS console:', len(t2), 'bytes'); print(t2[-1800:])
g_ = int.from_bytes(bytes(mm.get(0xfed80b00 + i, 0) for i in range(4)), 'little'); n_ = mm.get(0xfed80b04, 0) | mm.get(0xfed80b05, 0) << 8
print('start watch:', 'answered' if (itwatch[0x0d], itwatch[0x0e], itwatch[0x0f]) == (0x78, 1, 0x90) else f'NOT answered {itwatch}', '| hang guard:', f'{n_} s' if g_ & 1 and not g_ & 0xc and mm.get(0xfed80300, 0) & 0x80 and mm.get(0xfed80303, 0) & 0xf == 3 else 'off')
# the IOMMU stops the SMIs of an FCH whose place it does not know (measured in start 134, 2026-12-24)
print('SMI path:', 'open' if (smn_w.get(0x15600024) or [0])[-1] == 0x80001 else f'CLOSED, IOMMU L1 FCH location is {smn_w.get(0x15600024)}')
print('voltage controller:', ' '.join(f'{vrm[p][0xf0]:04x}/{vrm[p][0x23]:04x}/{vrm[p][0x28]:04x}' for p in (0, 1)), ' '.join(f'{x:08x}' for x in vrmint.values()), 'page', vrmpage[0], 'pins', mm.get(0xfed80d71, 0) & 3, mm.get(0xfed80d72, 0) & 3)
print('fans:', ' | '.join(f'{ec[c]:02x} ' + ec[b:b+6].hex() for c, b in zip((0x15, 0x16, 0x17, 0x7f, 0xa7), (0x60, 0x68, 0x70, 0x78, 0xa0))), f'main {ec[0]:02x} {ec[0x13]:02x} {ec[0x14]:02x} sensors {ec[0x51]:02x} bank2 {ecb[2][0x1e]:02x} pump {'on' if pump_on() else 'OFF'}')
address_check()
print(f'flash: {len(flash.writes)} program commands, {sum(n for _, n in flash.writes)} bytes, '
      + (f'range {min(a for a, _ in flash.writes):#x}-{max(a+n for a, n in flash.writes):#x}' if flash.writes else 'none')
      + f', {len(flash.bad)} rule violations')
for b in flash.bad[:10]: print('  BAD', b)
orig = pathlib.Path(A.image).read_bytes()
d = [i for i in range(0, 32 << 20, 4096) if flash.d[i:i+4096] != orig[i:i+4096]]
print('changed 4 KiB blocks:', f'{d[0]:#x}-{d[-1]+4096:#x} ({len(d)})' if d else 'none')
if A.log:
    out = pathlib.Path(A.log); out.parent.mkdir(exist_ok=True, parents=True)
    t = bytes(flash.d[LOG[0]:LOG[1]]).rstrip(b'\xff'); out.write_bytes(t)
    import json
    rec = {'posts': posts, 'smn_w': {hex(a): [hex(x) for x in v] for a, v in smn_w.items()},
           'smn_r': {hex(a): n for a, n in smn_r.items()},
           'mmio_w': {hex(a): [n, [hex(x) for x in v]] for (a, n), v in mmio_w.items()},
           'msr_w': {hex(a): [hex(x) for x in v] for a, v in msr_w.items()},
           'msr_unknown': [hex(x) for x in sorted(msr_unknown)], 'irq': irqt,
           'io_w': {hex(a): [hex(x) for x in v[:8]] for a, v in iow.items()},
           'pci_w': {d.name: {f'{o:#x}/{n}': hex(v) for (o, n), v in d.writes.items()} for d in pci.values() if d.writes},
           'smu': smu.msgs, 'tables': [x.hex() for x in tables], 'cmos': cmos.hex(), 'notes': [f'{k} {m} x{n}' for (k, m), n in log.items()]}
    out.with_suffix('.json').write_text(json.dumps(rec, indent=1))
# B550 USB firmware: rebuild what the chipset received and compare it with the file in flash
if pt.data:
    fw = img[UP+0xa0100c:UP+0xa0100c+0x1c000]; got = bytearray(0x20000)
    for a_, v_ in pt.data.items():
        lo_ = a_ if a_ < 0x8000 else 0x8000 + a_; struct.pack_into('<H', got, lo_, v_ & 0xffff); struct.pack_into('<H', got, lo_ + 0x8000, v_ >> 16)
    print(f'USB firmware: {len(pt.data)} writes, received data', 'matches the flash' if got[:0x1c000] == fw and not any(got[0x1c000:]) else 'DIFFERS')
if len(cpus) > 1:
    ok_ = [l for l in loads if not l[2]]
    print(f'microcode: {len(ok_)} loads done by {len({l[0] >> 1 for l in ok_})} cores, {len(loads) - len(ok_)} refused {sorted(l[0] for l in loads if l[2])}, from', 'RAM' if all(l[1] < 0xff000000 for l in loads) else 'THE FLASH CHIP')
    if A.watch_rom: print(f'reads of the flash window: {romreads[1]} while it programs, {romreads[0]} others by threads other than CPU 0')
    print('threads:', dict(collections.Counter(c.state for c in cpus[1:])), [(c.id, c.err) for c in cpus if c.err][:4])
    skip_ = {0xc0010111, 0x10, 0x1b, 0xc0010020}
    b_ = cpus[0].msr; bad = collections.defaultdict(list)
    for c in cpus[1:]:
        for k_ in set(b_) | set(c.msr):
            if k_ not in skip_ and b_.get(k_, 0) != c.msr.get(k_, 0): bad[k_, c.msr.get(k_, 0)].append(c.id)
    for (k_, v_), ids in sorted(bad.items()): print(f'  MSR {k_:08x}: first thread {b_.get(k_, 0):x}, {v_:x} on {len(ids)} threads: {" ".join(map(str, ids))}')
    sb = [c.msr.get(0xc0010111, 0) for c in cpus]; print('SMM bases:', hex(min(sb)), hex(max(sb)), 'unique' if len(set(sb)) == len(sb) else f'{len(set(sb))} distinct')
