#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Test tools/write_test.sh and tools/bin/flashrom-testblock without hardware. The test-block build
# carries an emulated MX25U25643G (same commands, same filter as on the real controller); a copy of
# the backup stands in for the BIOS chip. The real chip is never opened here.
cd "$(dirname "$0")/.." || exit 1
top=$PWD; T=$top/build/writetest; S=tools/write_test.sh; TB=$top/tools/bin/flashrom-testblock; bad=0
rm -rf "$T"; mkdir -p "$T"; chmod 700 "$T"
chip=$T/chip.bin; bak=dumps/factory-F20c-live.rom
fresh() { install -m 600 $bak "$chip"; }
dummy() { echo "dummy:emulate=MX25U25643G,image=$chip$1"; }
ok() { echo "PASS  $1"; }; no() { echo "FAIL  $1"; bad=1; }
run() { # name, wanted exit, wanted text, programmer suffix, [env...]
  name=$1; want=$2; text=$3; sfx=$4; shift 4; n=$((${n:-0}+1))
  out=$(env B550_TEST_PROGRAMMER="$(dummy "$sfx")" B550_WT_DIR="$T/run$n" "$@" $S --run 2>&1 < /dev/null); got=$?
  if [ $got = "$want" ] && grep -q -- "$text" <<< "$out"; then ok "$name"; else no "$name (exit $got, wanted $want)"; echo "$out" | tail -4 | sed 's/^/      /'; fi; }
same() { cmp -s "$chip" $bak && ok "$1: chip identical to the backup" || no "$1: chip differs from the backup"; }
onlyblock() { python3 - "$chip" $bak <<'PY' && ok "$1: only the test block differs" || no "$1: something outside the test block differs"
import sys
a=open(sys.argv[1],'rb').read(); b=open(sys.argv[2],'rb').read()
sys.exit(0 if a[:0xc00000]==b[:0xc00000] and a[0xc01000:]==b[0xc01000:] and a!=b else 1)
PY
}
build/fence_test > /dev/null 2>&1 || cc -O1 -o build/fence_test tests/fence_test.c
build/fence_test | grep -q 'all cases pass' && ok "command filter: unit test" || no "command filter: unit test"
diff <(sed -n '/^+++ b\/include\/b550_fence.h/,/^diff /p' tools/flashrom-1.8.0-testblock.patch | grep '^+' | grep -v '^+++' | cut -c2-) <(grep -v SPDX tools/b550_fence.h) > /dev/null \
  && ok "the patch carries the same filter as tools/b550_fence.h" || no "the patch and tools/b550_fence.h differ"
(cd tools/bin && sha256sum -c --quiet SHA256SUMS) && ok "tools/bin matches its SHA256SUMS" || no "tools/bin hashes"

fresh
out=$($S 2>&1); [ $? = 2 ] && ok "without --run nothing happens" || no "without --run"
out=$(B550_TEST_PROGRAMMER=ch341a_spi $S --run 2>&1); [ $? = 2 ] && ok "other programmers are refused" || no "other programmers"
if [ "$(id -u)" != 0 ]; then out=$($S --run 2>&1); [ $? = 2 ] && grep -q "as root" <<< "$out" && ok "real chip needs root" || no "real chip needs root"; fi
same "after the refusals"

run "normal run: writable"               0 "RESULT: WRITABLE"        ""
same "after the normal run"
[ -f "$T/run1/a.rom" ] && [ ! -e "$T/run1/b.rom" ] && [ "$(stat -c %a "$T/run1/a.rom")" = 400 ] && ok "first read kept private, the others removed" || no "kept files"

printf 'X' | dd of="$chip" bs=1 seek=$((0xc00010)) conv=notrunc status=none
run "test block not empty: refused"      2 "not empty any more"      ""
fresh; printf 'X' | dd of="$chip" bs=1 seek=$((0xd00000)) conv=notrunc status=none
run "area around it not empty: refused"  2 "not empty any more"      ""
fresh
run "chip protection bits set: stops"    1 "protection bits are set" ",spi_status=0x3c"
same "after the protected run"
run "program command refused by the chip" 1 "NOT WRITABLE from the running system" ",spi_blacklist=12"
same "after the refused program"
run "write-enable refused"               1 "NOT WRITABLE from the running system" ",spi_blacklist=06"
same "after the refused write-enable"
run "erase command unavailable: nothing written" 1 "NOT WRITABLE from the running system" ",spi_blacklist=21"
same "after the unavailable erase"
cat > "$T/noerase" <<F
#!/bin/bash
# passes the first write on to the real build, fails the second one (the erase) without doing anything
n=\$(cat "$T/noerase.n" 2>/dev/null || echo 0); n=\$((n+1)); echo \$n > "$T/noerase.n"
[ \$n = 1 ] && exec "$TB" "\$@"; echo "FAILED (simulated erase failure)"; exit 3
F
chmod +x "$T/noerase"
run "erase fails after a good write: said so" 1 "write ok: 1, erase ok: 0" "" B550_RO="$TB" B550_TB="$T/noerase"
onlyblock "after the failed erase"
run "a later run refuses while the block holds data" 2 "not empty any more" ""
fresh

cat > "$T/flaky" <<'F'
#!/bin/bash
for a in "$@"; do [ "$a" = --wp-status ] && { printf 'Protection range: start=0x00000000 length=0x00000000 (none)\nProtection mode: disabled\n'; exit 0; }; done
while [ $# -gt 0 ]; do [ "$1" = -r ] && f=$2; shift; done
head -c 33554432 /dev/urandom > "$f"
F
chmod +x "$T/flaky"
run "unstable reads: nothing written"    1 "two reads differ"        "" B550_RO="$T/flaky" B550_TB="$TB"
same "after the unstable reads"

# the build itself: it must not be able to touch anything but the test block
echo "00c01000:00c01fff test" > "$T/next.layout"; python3 - "$chip" "$T/next.rom" <<'PY'
import sys
a=bytearray(open(sys.argv[1],'rb').read()); a[0xc01000:0xc02000]=b'\x00'*4096; open(sys.argv[2],'wb').write(a)
PY
out=$("$TB" -p "$(dummy "")" -c MX25U25643G -l "$T/next.layout" -i test -N -w "$T/next.rom" 2>&1); [ $? != 0 ] && grep -q "TEST-BLOCK BUILD: refused" <<< "$out" && ok "the build refuses the block next door" || no "block next door"
same "after that"
out=$("$TB" -p "$(dummy "")" -c MX25U25643G -w out/b550-dual-32M.rom 2>&1); [ $? != 0 ] && grep -q "TEST-BLOCK BUILD: refused" <<< "$out" && ok "the build refuses a whole-image write" || no "whole-image write"
same "after that"
out=$("$TB" -p "$(dummy "")" -c MX25U25643G -E 2>&1); [ $? != 0 ] && ok "the build refuses a chip erase" || no "chip erase"
same "after that"
out=$("$TB" -p "$(dummy "")" -c MX25U25643G --wp-enable --wp-range 0,0x2000000 2>&1); [ $? != 0 ] && ok "the build refuses a protection change" || no "protection change"
same "after that"
rm -f "$chip" "$T/next.rom"; rm -rf "$T"/run*/
[ $bad = 0 ] && echo "ALL PASS" || { echo "SOME FAILED"; exit 1; }
