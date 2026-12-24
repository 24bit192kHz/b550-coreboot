#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# The boot switch (hook/) on the real CPU through KVM, see tests/hook_kvm.c.
# Usage: tests/hook_test.sh [HOOKED-IMAGE FLASH]   (default: the last build)
cd "$(dirname "$0")/.." || exit 1
stock=re/reset-image-0x62.bin; hooked=${1:-out/switch-image.bin}; flash=${2:-out/b550-dual-32M.rom}; mkdir -p build/hook
T=$(mktemp -d build/hook/t.XXXXXX); trap 'rm -rf "$T"' EXIT
H=build/hook_kvm; gcc -O2 -w -o $H tests/hook_kvm.c || exit 1
bad=0; n=0
ok() { n=$((n+1)); if [ "$1" = "$2" ]; then echo "ok   $3"; else echo "FAIL $3"; echo "     want: $2"; echo "     got:  $1"; bad=1; fi; }
st() { $H "$@" - 2>&1; }
S=0x9ffe878; C=0x0a27fff0
state() { img=$1; shift; $H $img $flash - state=$S "$@" | grep -v ^END; }
cm() { $H $hooked $flash - "$@" state=$S | sed -n 's/^END \(.*\) after.*e3-e7 \(..\) \(..\) \(..\) \(..\) \(..\).*/\1 \2\3\4\5\6/p'; }
co() { $H $hooked $flash - "$@" state=$C | sed -n 's/^END \(.*\) after.*e3-e7 \(..\) \(..\) \(..\) \(..\) \(..\).*/\1 \2\3\4\5\6/p'; }

for a in 0 1; do ok "$(state $hooked ap=$a)" "$(state $stock ap=$a)" "ap=$a, not armed: CPU state at the stock entry as without the switch, no DRAM write"; done
ref=$(state $stock)
ok "$(state $hooked cmos=ffffffffff)" "$ref" "CMOS all ones (battery lost): stock, same state"
ok "$(state $hooked cmos=5c01fe0000)" "$ref" "mode 1 (check): stock, same state after protected mode, no DRAM write"
ok "$(cm cmos=5c01fe0000)" "state reached 5c000000a3" "mode 1: disarmed, result a3 (image good)"
ok "$(cm cmos=5c01fd0000)" "state reached 5c01fd0000" "complement wrong: ignored"
ok "$(cm cmos=5d02fd0000)" "state reached 5d02fd0000" "magic wrong: ignored"
ok "$(cm cmos=5c07f80000)" "state reached 5c07f80000" "unknown mode: ignored"
ok "$(cm ap=1 cmos=5c02fd0000)" "state reached 5c02fd0000" "other threads never look at CMOS"
ok "$(co cmos=5c02fd0000)" "state reached 5c000000a5" "mode 2 (once): coreboot's reset vector reached, disarmed"
ok "$(cm cmos=5c02fd0000 stuck=e4)" "state reached 5c02000000" "mode byte cannot be cleared: stock"
ok "$(cm cmos=5c02fd0000 stuck=e5)" "state reached 5c00fd0000" "complement cannot be cleared: stock"
ok "$(co cmos=5c03fc0300)" "state reached 5c03fc02a5" "mode 3: coreboot, tries 3 -> 2"
ok "$(co cmos=5c03fc0100)" "state reached 5c03fc00a5" "mode 3: coreboot, tries 1 -> 0"
ok "$(cm cmos=5c03fc0000)" "state reached 5c03fc0000" "mode 3: no tries left, stock"
ok "$(cm cmos=5c03fc0400)" "state reached 5c03fc0400" "mode 3: impossible count, stock"
ok "$(cm cmos=5c03fc0300 stuck=e6)" "state reached 5c03fc0300" "mode 3: count cannot be written, stock"
ok "$(cm cmos=5c04fb0300)" "state reached 5c03fc0300" "mode 4: stock once, then mode 3"
ok "$(cm cmos=5c02fd0000 poke=1f10000:43)" "state reached 5c000000a1" "header magic damaged: stock, result a1"
ok "$(cm cmos=5c02fd0000 poke=1f1003f:55)" "state reached 5c000000a1" "header sum wrong: stock, result a1"
ok "$(cm cmos=5c02fd0000 poke=1f12345:5a)" "state reached 5c000000a2" "one image byte wrong: stock, result a2"
ok "$(state $hooked cmos=5c02fd0000 poke=1f12345:5a)" "$ref" "  and the CPU state is the reset state again"
erased=$T/erased.bin; cp dumps/factory-F20c-live.rom $erased; chmod 600 $erased
ok "$($H $hooked $erased - cmos=5c02fd0000 state=$S | grep -v ^END)" "$ref" "coreboot area empty: stock, same state"
# Random CMOS: never anything but stock (the chance to hit a valid pattern is 4 in 16 million)
rnd() { v=$(od -An -N5 -tx1 /dev/urandom | tr -d ' \n'); [ "$(state $hooked cmos=$v)" = "$ref" ] && echo same; }
for i in $(seq 5); do for j in $(seq 8); do rnd & done; wait; done > $T/rnd
ok "$(grep -c same $T/rnd)" 40 "40 random CMOS contents: always stock, same state"
# What the stock code does afterwards, with this board's own MSR values, up to the point where
# it stops because there is no PSP to talk to
M="msr=baseline/msr-cpu0.txt stop=3040"
for a in 0 1; do
  $H $stock $flash $T/a$a ap=$a $M > $T/ae$a & $H $hooked $flash $T/b$a ap=$a $M > $T/be$a &
  $H $hooked $flash $T/c$a ap=$a $M cmos=5c01fe0000 > $T/ce$a &
  $H $hooked $flash $T/d$a ap=$a $M state=$S hole=1 > $T/de$a &
done; wait
drop() { grep -vE '^(out 7[23]|in 73)/1' "$1" | head -n $2; }
for a in 0 1; do
  lines=$(drop $T/a$a 99999 | wc -l); [ $lines -gt 100 ] && lines=$((lines - 40))
  ok "$(drop $T/b$a $lines | md5sum)" "$(drop $T/a$a $lines | md5sum)" "ap=$a: the stock code's next $lines accesses to hardware are the same"
  ok "$(drop $T/c$a $lines | md5sum)" "$(drop $T/a$a $lines | md5sum)" "  also after the check mode"
  ok "$(drop $T/d$a $lines | md5sum) $(grep -c 9ffa $T/d$a)" "$(drop $T/a$a $lines | md5sum) 0" "  and nothing reads the switch's page (page removed from the machine)"
done
echo "$n checks, $([ $bad = 0 ] && echo all passed || echo FAILURES)"; exit $bad
