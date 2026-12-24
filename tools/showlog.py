#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Print the coreboot log: showlog.py dump.rom (32 MiB readback) or showlog.py log.bin (from read_log.sh or b550_flash.py log)

It holds up to three starts, one after the other. The dual image logs to 0xa10000-0xa90000, the older bring-up
image to 0x1a41000-0x1ac0000."""
import sys
d = open(sys.argv[1], 'rb').read()
assert len(d) in (1 << 25, 0x7f000, 0x80000), 'expected a 32 MiB readback or a 508 or 512 KiB log read'
if len(d) == 1 << 25:
    dual = d[0x1f10000:0x1f10008] == b'B550CB01' or set(d[0xa10000:0xa90000]) != {255}	# empty in every other image
    d = d[0xa10000:0xa90000] if dual else d[0x1a41000:0x1ac0000]
log = d.replace(b'\xff', b'')
sys.stdout.write(log.decode('utf-8', 'replace') if log else 'no log: coreboot did not reach its console\n')
