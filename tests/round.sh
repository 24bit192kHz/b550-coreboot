#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# The offline tests of the dual image, in parts that can run side by side. Once before: tests/prepare.sh
#   tests/round.sh a|b|c DIR [IMAGE]    a: emulator, switch, checks (about 1 min)   b: flash, boot and log tools (about 2 min)   c: Linux on 32 threads, alone
#   SKIP_FLASHTOOL=1: that tool did not change
# Results in DIR, one line per test on the screen.
cd "$(dirname "$0")/.." || exit 1
R=${2:?result folder}; mkdir -p "$R"; I=${3:-out/b550-dual-32M.rom}; py=tools/venv/bin/python; bad=$R/.bad-$1; : > "$bad"
t() { local n=$1; shift; case $n in flashtool) [ "$SKIP_FLASHTOOL" ] && return;; esac
  if "$@" > "$R/$n.txt" 2>&1; then echo "ok    $n: $(grep -v '^$' "$R/$n.txt" | tail -1 | cut -c1-110)"; else echo "FAIL  $n: $(tail -1 "$R/$n.txt" | cut -c1-160)"; echo "$n" >> "$bad"; fi; }
case $1 in
a) t faults emu/faults.sh "$I" 200 & t hook tests/hook_test.sh "$(dirname "$I")/switch-image.bin" "$I" & t checksums python3 -I tests/stock_checksums.py & t ram python3 -I tools/b550_ram.py "$I" --need-xmp &
   t qflash python3 -I tests/qflash_check.py "$I" & t logcode build/flash_log_test_dual "$I" & t fence build/dual_fence_test & t fence-testblock build/fence_test & t tables python3 -I tests/board_tables_test.py &;;
b) export B550_DUAL=$I; t flashtool $py tests/flash_tool_test.py & t boottool $py tests/boot_tool_test.py & t readlog tests/read_log_test.sh & wait; t writetest tests/write_test_test.sh;;    # it refuses to run next to another flashrom
c) t linux tests/board_linux.sh "$I"; t linux-uefi env PAYLOAD=U DIR=build/board-uefi tests/board_linux.sh "$I";;
esac
wait; [ ! -s "$bad" ] && echo "PART $1 PASSES" || { echo "PART $1 FAILED: $(tr '\n' ' ' < "$bad")"; exit 1; }
