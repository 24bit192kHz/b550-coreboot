#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Decode the coreboot breadcrumbs in CMOS bank 1 (bytes e0-ff).

  read_crumbs.py          read them from this machine. Needs root. Touches only the two CMOS
                          ports 0x72/0x73: 32 index writes and 32 data reads, no other hardware.
  read_crumbs.py FILE     decode a saved 256-byte CMOS file instead (emu.py --cmos-out)

Run it under the vendor firmware after a test, before anything clears the CMOS.
"""
import os, sys

def live():
    f = os.open('/dev/port', os.O_RDWR)
    try:
        keep = os.pread(f, 1, 0x72)
        out = bytearray(256)
        for i in range(0xe0, 0x100):
            os.pwrite(f, bytes([i]), 0x72); out[i] = os.pread(f, 1, 0x73)[0]
        os.pwrite(f, keep, 0x72)
        return bytes(out)
    finally:
        os.close(f)

PROGRESS = ['bootblock C code', 'romstage', 'ramstage', 'PCI devices found', 'devices started',
            'ACPI tables written', 'payload loaded', 'jump to the payload']
FOUND = ['device in the x16 slot', 'device in M2A_CPU', 'B550 chipset', 'B550 USB firmware running']

UEFI = ['start', 'driver core', 'timer', 'boot manager', 'screen and keyboard connected', 'starting a boot entry',
        'the operating system took over', 'nothing to boot found']

# First two bytes of the drivers' file GUIDs (made from build/edk2-ws/report.txt)
DRIVERS = {0x0004: 'PciBusDxe', 0x04ef: 'StatusCodeHandlerRuntimeDxe', 0x0c28: 'GraphicsConsoleDxe', 0x0e91: 'XhciDxe', 0x0fce: 'DevicePathDxe',
         0x12b7: 'UsbBusDxe', 0x145a: 'AtaBusDxe', 0x1fe7: 'CpuIo2Dxe', 0x20ee: 'LogoDxe', 0x2775: 'BootGraphicsResourceTableDxe',
         0x2efa: 'UhciDxe', 0x3912: 'AcpiPlatform', 0x3cb4: 'AtaAtapiPassThruDxe', 0x42fe: 'SetupBrowser', 0x430e: 'EhciDxe',
         0x4886: 'CpuDxe', 0x4ce2: 'PlatDriOverrideDxe', 0x4d62: 'HiiDatabase', 0x59bb: 'SataController', 0x5bdc: 'BootManagerMenuApp',
         0x62aa: 'UsbMouseDxe', 0x62cf: 'UsbKbDxe', 0x6dd0: 'EbcDxe', 0x7257: 'PcdDxe', 0x78fe: 'Fat',
         0x7b65: 'PcRtc', 0x7f0a: 'CapsuleRuntimeDxe', 0x8196: 'LocalApicTimerDxe', 0x8272: 'MonotonicCounterRuntimeDxe', 0x8642: 'SmbiosDxe',
         0x8f7b: 'PciPlatformDxe', 0x944a: 'BdsDxe', 0x97e9: 'SecurityStubDxe', 0x9973: 'Metronome', 0x9bc1: 'CfrSetupMenuDxe',
         0x9c0d: 'TimeDateSettingsDxe', 0xaa21: 'UiApp', 0xaa4e: 'BlSupportDxe', 0xafb6: 'EnglishDxe', 0xb2ed: 'GraphicsOutputDxe',
         0xb4a7: 'UsbMassStorageDxe', 0xb770: 'PciHostBridgeDxe', 0xbdf4: 'NvmExpressDxe', 0xc032: 'NullMemoryTestDxe', 0xc3d4: 'BootSplashConfigDxe',
         0xcb7f: 'DxeCore', 0xccc4: 'ScsiBus', 0xd67f: 'WatchdogTimer', 0xdcec: 'ConSplitterDxe', 0xe322: 'ScsiDisk',
         0xe3d8: 'ReportStatusCodeRouterRuntimeDxe', 0xe42c: 'AcpiTableDxe', 0xe4c7: 'ResetSystemRuntimeDxe', 0xe4d5: 'VariableRuntimeDxe', 0xea85: 'DisplayEngine',
         0xf399: 'ConPlatformDxe', 0xf39e: 'PartitionDxe', 0xf7b4: 'DiskIoDxe', 0xf8c4: 'RuntimeDxe'}
STEPS = ['', 'starting all drivers', 'collecting the boot entries', 'boot entries ready']

# One byte per driver, B550_MODULE_ID in B550Crumb.h, for the samples while a boot entry runs
MODULES = {0x02: 'AtaAtapiPassThruDxe', 0x08: 'CfrSetupMenuDxe', 0x0f: 'Metronome', 0x11: 'BdsDxe', 0x14: 'TimeDateSettingsDxe',
         0x15: 'DevicePathDxe', 0x16: 'ConSplitterDxe', 0x19: 'EbcDxe', 0x1b: 'LogoDxe', 0x1c: 'DxeCore', 0x1f: 'UsbKbDxe',
         0x23: 'GraphicsOutputDxe', 0x2c: 'CpuDxe', 0x36: 'SecurityStubDxe', 0x3c: 'PciBusDxe', 0x3f: 'GraphicsConsoleDxe', 0x41: 'UhciDxe',
         0x44: 'NvmExpressDxe', 0x46: 'PciHostBridgeDxe', 0x48: 'ConPlatformDxe', 0x4d: 'AtaBusDxe', 0x4f: 'PciPlatformDxe', 0x58: 'PcdDxe',
         0x5a: 'UsbMouseDxe', 0x5d: 'PcRtc', 0x5e: 'CapsuleRuntimeDxe', 0x6e: 'WatchdogTimer', 0x70: 'EnglishDxe', 0x72: 'AcpiTableDxe',
         0x73: 'ResetSystemRuntimeDxe', 0x74: 'MonotonicCounterRuntimeDxe', 0x77: 'UiApp', 0x7b: 'ScsiDisk', 0x80: 'SmbiosDxe', 0x8e: 'AcpiPlatform',
         0x8f: 'UsbBusDxe', 0x91: 'CpuIo2Dxe', 0x99: 'BootSplashConfigDxe', 0xa5: 'BlSupportDxe', 0xab: 'HiiDatabase', 0xaf: 'UsbMassStorageDxe',
         0xb1: 'PlatDriOverrideDxe', 0xb2: 'BootGraphicsResourceTableDxe', 0xb3: 'StatusCodeHandlerRuntimeDxe', 0xb7: 'ScsiBus', 0xbd: 'RuntimeDxe',
         0xc2: 'PartitionDxe', 0xc5: 'LocalApicTimerDxe', 0xc7: 'ReportStatusCodeRouterRuntimeDxe', 0xc9: 'BootManagerMenuApp', 0xcb: 'Fat',
         0xcf: 'DisplayEngine', 0xd3: 'SetupBrowser', 0xd4: 'XhciDxe', 0xdb: 'PayloadEntry', 0xdf: 'EhciDxe', 0xe7: 'NullMemoryTestDxe',
         0xeb: 'VariableRuntimeDxe', 0xf0: 'SataController', 0xf3: 'DiskIoDxe'}
def module(i): return {0: 'unknown code', 0xfe: 'a driver from an add-in card', 0xff: 'the boot loader'}.get(i) or MODULES.get(i, f'program {i:02x}')

def uefi_boot(c):
    out = [f'UEFI: boot entry number {c[0xfb] & 15} was running when it stopped, timer counted {c[0xfa]} s, {c[0xff] & 15} application(s) loaded, priority level {(c[0xff] >> 4) * 4}']
    chain = [f'{module(c[0xf3])} + {c[0xf4] | c[0xf5] << 8:#x}']
    if c[0xf6]: chain.append(f'{module(c[0xf6])} + {c[0xf7] | c[0xf8] << 8:#x}')
    if c[0xf9]: chain.append(module(c[0xf9]))
    out.append('UEFI: last sample: in ' + ', called from '.join(chain))
    l = c[0xfc] | c[0xfd] << 8 | c[0xfe] << 16
    out.append(f'UEFI: innermost place in the boot loader: image offset {l:#x}' if l else 'UEFI: no boot loader on the stack')
    return out

def uefi_detail(c):
    if c[0xfb] & 0xf0 == 0x10: return uefi_boot(c)
    drv = c[0xf4] | c[0xf5] << 8
    name = DRIVERS.get(drv, 'a driver from an add-in card' if drv == 0xffff else f'driver {drv:04x}')
    dev = ' behind '.join(f'{x >> 3:02x}.{x & 7}' for x in dict.fromkeys((c[0xf8], c[0xf7])) if x != 0xff)
    out = [f'UEFI: {c[0xf3]} driver starts, the last one {name}' + (f' on PCI {dev}' if dev else '') + {1: ', STILL RUNNING when it stopped', 2: ', finished'}.get(c[0xf6], '')]
    if c[0xf9]: out.append('UEFI: stopped while asking ' + ' or '.join(n for d, n in DRIVERS.items() if d & 0xff == c[0xf9]) + ' about a device')
    out.append(f'UEFI: timer counted {c[0xfa]} s' + (f', step: {STEPS[c[0xfb]]}' if 0 < c[0xfb] < len(STEPS) else ''))
    return out

def decode(c):
    lines = ['CMOS e0-ef: ' + c[0xe0:0xf0].hex(' '), 'CMOS f0-ff: ' + c[0xf0:0x100].hex(' ')]
    if not any(c[0xe0:0x100]):
        return lines + ['Nothing recorded: coreboot did not run, or the CMOS was cleared since.']
    if c[0xe3] == 0x5c or c[0xe7]:
        m = c[0xe4] if c[0xe3] == 0x5c and c[0xe4] ^ c[0xe5] == 0xff else 0
        lines.append('boot switch: next start ' + {1: 'checks the image, then stock', 2: 'coreboot once', 3: f'coreboot, {c[0xe6]} tries left', 4: 'stock once, then coreboot'}.get(m, 'stock')
                     + '; last result ' + {0: 'none', 0xa1: 'a1 bad header in the chip', 0xa2: 'a2 image in the chip damaged', 0xa3: 'a3 image good (check only)',
                                           0xa4: 'a4 copy in memory damaged', 0xa5: 'a5 coreboot was started'}.get(c[0xe7], f'{c[0xe7]:02x} ?'))
        if c[0xe7] in range(0xa1, 0xa5): return lines
    lines.append('first instruction of our code ran' if c[0xf0] == 0x10 else f'f0 = {c[0xf0]:02x}: first-instruction mark missing')
    if c[0xf1] == 0xd3:
        lines.append('PROBE PASSED: three resets were counted, then the board stayed on')
    elif c[0xee] == c[0xef] ^ 0xff and 1 <= c[0xee] <= 3:
        lines.append(f'probe was stopped during lap {c[0xee]} of 3 (it restarts from there)')
    elif c[0xf1] == 0x11:
        lines.append('bring-up image: reached the C code of the bootblock')
    if c[0xeb] == 0xb5:
        got = [n for i, n in enumerate(PROGRESS) if c[0xe8] >> i & 1]
        miss = [n for i, n in enumerate(PROGRESS) if not c[0xe8] >> i & 1]
        lines.append('reached: ' + (', '.join(got) or 'nothing'))
        lines.append('NOT reached: ' + ', '.join(miss) if miss else 'the boot got all the way to the payload')
        lines.append('found: ' + (', '.join(n for i, n in enumerate(FOUND) if c[0xe9] >> i & 1) or 'nothing')
                     + ('' if c[0xe9] & 0xf == 0xf or not c[0xe8] & 0x10 else
                        '; MISSING: ' + ', '.join(n for i, n in enumerate(FOUND) if not c[0xe9] >> i & 1)))
        if c[0xe8] & 0x10: lines.append(f'CPU threads that answered: {c[0xea]} of 32')
    if c[0xeb] == 0xb5 and (c[0xec] or c[0xed]):
        lines.append('UEFI reached: ' + ', '.join(n for i, n in enumerate(UEFI) if c[0xec] >> i & 1)
                     + (f' (last: {UEFI[c[0xed] - 1]})' if 1 <= c[0xed] <= 8 else ''))
    if c[0xf2] == 0xcc: lines += uefi_detail(c)
    if c[0xf2] == 0xcb and c[0xf3] < 12:
        ring = [c[0xf4 + (c[0xf3] + i) % 12] for i in range(12)]
        lines.append('last POST codes, oldest first: ' + ' '.join(f'{x:02x}' for x in ring))
    if c[0xe0]:
        lines.append(f'SMIs handled: {c[0xe0]} (last command {c[0xe1]:02x}, source {c[0xe2]:02x})')
    return lines

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] in ('-h', '--help'): sys.exit(__doc__)
    data = open(sys.argv[1], 'rb').read() if len(sys.argv) > 1 else live()
    if len(data) != 256: sys.exit('need 256 bytes')
    print('\n'.join(decode(data)))
