#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Save what the emulator needs to know about this PC into baseline/. Run it as root under the vendor BIOS.
# It only reads. The files hold serial numbers: do not share them.
set -euo pipefail
cd "$(dirname "$0")/.."; b=baseline; umask 077; mkdir -p $b/acpi
[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }
grep -qi coreboot /sys/class/dmi/id/bios_vendor && { echo "start the vendor BIOS first"; exit 1; }
command -v lspci > /dev/null || { echo "missing: lspci"; exit 1; }
modprobe msr
lspci -xxxx > $b/lspci-xxxx.txt; lspci -vvv > $b/lspci-vvv.txt 2> /dev/null; cat /proc/cpuinfo > $b/cpuinfo.txt
cat /sys/firmware/acpi/tables/IVRS > $b/acpi/IVRS
python3 -I - > $b/msr-cpu0.txt << 'P'
import os
f = os.open('/dev/cpu/0/msr', os.O_RDONLY)
for a in '''
  10 174 175 176 179 17a 17b 1b 200 201 202 203 204 205 206 207 208 209 20a 20b 20c 20d 20e 20f 250 258 259 268 269 26a 26b 26c 26d
  26e 26f 277 2ff 8b c0000080 c0010010 c0010015 c0010016 c0010017 c0010018 c0010019 c001001a c001001d c001001f c0010055 c0010058
  c0010061 c0010062 c0010063 c0010064 c0010065 c0010066 c0010067 c0010068 c0010069 c001006a c001006b c0010071 c0010073 c0010074
  c0010111 c0010112 c0010113 c0010114 c0010117 c0010118 c0010119 c001011a c0010140 c0010141 c0010200 c0010201 c0010292 c0010293
  c0010294 c0010296 c0010299 c001029a c001029b c00102b0 c00102b1 c00102b3 c00102f0 c0011002 c0011003 c0011004 c0011005 c0011020
  c0011021 c0011022 c0011023 c0011028 c0011029 c001102a c001102b c001102c c001102d c00110a2 c00110e0 c00110e1 c00110e2 c00110e3 fe
'''.split():
    try: v = '%016x' % int.from_bytes(os.pread(f, 8, int(a, 16)), 'little')
    except OSError: v = 'err'
    print(a, v)
P
chown -R --reference=. $b; ls -l $b
