#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Arm coreboot for one start and restart with a plain PCI reset. Run as root under the stock BIOS.
#   start_once.sh [uefi | menu]
# The stock reset code would tell the board's start watch to expect a stock start, see docs/hardware.md.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }
if pgrep -f 'b550_flas[h]\.py|flashro[m] ' > /dev/null; then echo "a flash program is running, not restarting"; exit 1; fi
echo pci > /sys/kernel/reboot/type; echo warm > /sys/kernel/reboot/mode
[ "$(cat /sys/kernel/reboot/type /sys/kernel/reboot/mode | tr '\n' ' ')" = "pci warm " ] || { echo "restart method not set, not restarting"; exit 1; }
python3 -I tools/b550_boot.py once "$@"
python3 -I tools/b550_boot.py status | tee /dev/stderr | grep -q 'next start: *coreboot once' || { echo "not armed, not restarting"; exit 1; }
sync; systemctl reboot
