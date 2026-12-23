#!/bin/bash
# Boot the probe image four times with the CMOS carried over, as the board does:
# three resets through 0xcf9, then it must stay on at POST code c3. No flash write at all.
cd "$(dirname "$0")/.." || exit 1
R=build/emu/probe; IMG=${1:-out/b550-probe-32M.rom}
rm -rf $R; mkdir -p $R; head -c 256 /dev/zero > $R/cmos0
for n in 1 2 3 4; do
  nice tools/venv/bin/python emu/emu.py "$IMG" --cpus 1 --max-seconds 60 --cmos $R/cmos$((n-1)) --cmos-out $R/cmos$n > $R/boot$n.out 2>&1
done
exec python3 -I emu/probe_check.py "$R"
