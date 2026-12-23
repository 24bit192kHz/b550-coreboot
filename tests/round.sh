#!/bin/bash
# Once before: tests/prepare.sh
# The whole offline test list for both dual images, in parts that can run side by side.
#   tests/round.sh a|b|c DIR     a: emulator, switch, checks (about 1 min)   b: flash, boot and log tools (about 2 min)   c: Linux on 32 threads, alone
#   IMAGE=careful|fast: tests of that image and of the tools, not of the other image   SKIP_FLASHTOOL=1: that tool did not change
# Results in DIR, one line per test on the screen.
cd "$(dirname "$0")/.." || exit 1
R=${2:?result folder}; mkdir -p "$R"; C=out/b550-dual-32M.rom; F=out/fast/b550-dual-32M.rom; py=tools/venv/bin/python; bad=$R/.bad-$1; : > "$bad"
t() { local n=$1; shift; case $n in *-fast) [ "$IMAGE" = careful ] && return;; *-careful) [ "$IMAGE" = fast ] && return;; esac; case $n in flashtool*) [ "$SKIP_FLASHTOOL" ] && return;; esac
  if "$@" > "$R/$n.txt" 2>&1; then echo "ok    $n: $(grep -v '^$' "$R/$n.txt" | tail -1 | cut -c1-110)"; else echo "FAIL  $n: $(tail -1 "$R/$n.txt" | cut -c1-160)"; echo "$n" >> "$bad"; fi; }
case $1 in
a) t faults-careful emu/faults.sh $C 200 & t faults-fast env DIR=build/emu-fast emu/faults.sh $F 200 & t hook tests/hook_test.sh &
   t checksums python3 -I tests/stock_checksums.py & t ram-careful python3 -I tools/b550_ram.py $C --need-xmp & t ram-fast python3 -I tools/b550_ram.py $F --need-xmp &
   t qflash-careful python3 -I tests/qflash_check.py $C & t qflash-fast python3 -I tests/qflash_check.py $F &
   t logcode-careful build/flash_log_test_dual $C & t logcode-fast build/flash_log_test_dual $F & t fence build/dual_fence_test &;;
b) for v in careful fast; do f=$C; [ $v = fast ] && f=$F
     t flashtool-$v env B550_DUAL=$f $py tests/flash_tool_test.py & t boottool-$v env B550_DUAL=$f $py tests/boot_tool_test.py & t readlog-$v env B550_DUAL=$f tests/read_log_test.sh &
   done;;
c) t linux-careful tests/board_linux.sh $C; t linux-fast env DIR=build/board-fast tests/board_linux.sh $F;;
esac
wait; [ ! -s "$bad" ] && echo "PART $1 PASSES" || { echo "PART $1 FAILED: $(tr '\n' ' ' < "$bad")"; exit 1; }
