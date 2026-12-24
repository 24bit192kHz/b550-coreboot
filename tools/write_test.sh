#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Prove that the BIOS chip can be erased and written from the running system, without touching
# anything the firmware uses. It writes a pattern into ONE empty 4 KiB block at 0xc00000 (the middle
# of 4.3 MiB that is empty in the backup, the official file and both test images), checks it, erases
# the block again and checks that the whole chip is exactly as it was.
#
#   tools/write_test.sh --run        (real chip: as root)
#
# Stock flashrom is NOT used: on this chipset its driver has no 4-byte addressing, so it would switch
# the chip's address mode under the running BIOS. Two own builds of flashrom 1.8.0 are used instead:
#   tools/bin/flashrom-readonly    cannot write at all: does the four full reads
#   tools/bin/flashrom-testblock   can erase and program only this one block: does the two writes
# Neither build writes the chip's status or configuration register or changes its address mode.
# Exit 0 = both erase and write work. Exit 1 = they do not (the reason is printed). Exit 2 = refused.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); top=$(cd "$here/.." && pwd)
prog=${B550_TEST_PROGRAMMER:-internal}; TB=${B550_TB:-$here/bin/flashrom-testblock}
die() { echo "REFUSED: $*" >&2; exit 2; }
[ "${1:-}" = --run ] || die "nothing done. Read the comment at the top of this script, then: tools/write_test.sh --run"
case $prog in
  internal) RO=${B550_RO:-$here/bin/flashrom-readonly}; [ "$(id -u)" = 0 ] || die "run this as root" ;;
  dummy:*)  RO=${B550_RO:-$TB}; echo "TEST against flashrom's emulated chip, no hardware is touched." ;;
  *) die "unknown programmer $prog" ;;
esac
if [ -z "${B550_RO:-}${B550_TB:-}" ]; then (cd "$here/bin" && sha256sum -c --quiet SHA256SUMS) || die "tools/bin does not match its SHA256SUMS"; fi
[ -x "$RO" ] && [ -x "$TB" ] || die "the two flashrom builds are missing in tools/bin"
bak=$top/dumps/factory-F20c-live.rom; [ -f "$bak" ] || die "no backup in dumps/"
stamp=$(date +%Y%m%d-%H%M%S); d=${B550_WT_DIR:-$top/dumps/writetest-$stamp}; mkdir -p "$d"; chmod 700 "$d"
exec 9> "$top/dumps/.write_test.lock"; [ "$(id -u)" != 0 ] || chown --reference="$top" "$top/dumps/.write_test.lock" "$d"; flock -n 9 || die "another run is active"
pgrep -x "flashrom|flashrom-readon|flashrom-testbl|flashprog" > /dev/null && die "another flashrom is running"
trap '' HUP PIPE
log=$d/log.txt; : > "$log"; chmod 600 "$log"
say() { echo "$*" >> "$log"; echo "$*" 2>/dev/null || true; }	# a closed terminal must not stop the run half way
fr() { local r=0; echo "--- $*" >> "$log"; "$@" > "$d/last.txt" 2>&1 || r=$?; cat "$d/last.txt" >> "$log"; return $r; }
rd() { fr "$RO" -p "$prog" -c MX25U25643G -r "$d/$1.rom" && [ "$(stat -c %s "$d/$1.rom")" = 33554432 ]; }
wr() { fr "$TB" -p "$prog" -c MX25U25643G -l "$d/layout" -i test -N -w "$d/$1.rom" && grep -q VERIFIED "$d/last.txt"; }
cmpx() { python3 - "$d/$1.rom" "$d/$2.rom" <<'PY'
import sys
a=open(sys.argv[1],'rb').read(); b=open(sys.argv[2],'rb').read(); B=0xc00000
out=[i for i in range(0,len(a),4096) if i!=B and a[i:i+4096]!=b[i:i+4096]]
x,y=a[B:B+4096],b[B:B+4096]
print('block', 'same' if x==y else 'differs', '| outside', 'same' if not out else 'DIFFERS at '+' '.join(hex(i) for i in out[:8]))
PY
}
echo "00c00000:00c00fff test" > "$d/layout"

say "1/7  the chip's own write protection"
fr "$RO" -p "$prog" -c MX25U25643G --wp-status || { say "FAILED: the chip did not answer, see $log"; exit 1; }
wp=$(grep -E '^Protection (range|mode)' "$d/last.txt" | tr '\n' ' '); say "     $wp"
grep -q 'Protection mode: disabled' "$d/last.txt" && grep -q 'length=0x00000000' "$d/last.txt" || { say "RESULT: NOT WRITABLE as it is: the chip's protection bits are set. Nothing was written."; exit 1; }

say "2/7  two full reads of the chip as it is now"
rd a || { say "FAILED: read, see $log"; exit 1; }; rd a2 || { say "FAILED: second read, see $log"; exit 1; }
cmp -s "$d/a.rom" "$d/a2.rom" || { say "FAILED: the two reads differ, nothing was written"; exit 1; }
rm -f "$d/a2.rom"; chmod 400 "$d/a.rom"
python3 - "$d/a.rom" "$bak" "$d/w.rom" > "$d/last.txt" <<'PY' && say "$(cat "$d/last.txt")" || { say "$(cat "$d/last.txt")"; say "REFUSED: nothing was written"; exit 2; }
import sys
a=open(sys.argv[1],'rb').read(); bak=open(sys.argv[2],'rb').read()
lo,hi,B=0xa06000,0xe3f000,0xc00000
if a[lo:hi]!=b'\xff'*(hi-lo): print("     the area around the test block is not empty any more"); sys.exit(1)
print("     test block and the 4.3 MiB around it are empty; %d bytes differ from the backup (settings the BIOS saved since)" % sum(x!=y for x,y in zip(a,bak)))
pat=b'b550 write test '+bytes((i*73+29)&0xff for i in range(4096-16))
open(sys.argv[3],'wb').write(a[:B]+pat+a[B+4096:])
PY
chmod 600 "$d/w.rom"

say "3/7  write the pattern into the block"
wrote=1; wr w || wrote=0
say "4/7  full read"
rd b || { say "FAILED: read after the write, see $log. Do not restart the PC before this is understood."; exit 1; }
vs_w=$(cmpx b w); vs_a=$(cmpx b a); say "     against the pattern image: $vs_w"
case "$vs_w$vs_a" in *DIFFERS*) say "STOP: something outside the test block changed. Reads are kept in $d. Do not restart the PC before this is understood."; exit 1;; esac
if [ "$vs_a" = "block same | outside same" ]; then
  say "RESULT: NOT WRITABLE from the running system: the write was refused or ignored, the chip is unchanged."
  grep -E 'refused|rror|FAILED|limited' "$log" | grep -v '^RESULT' | tail -3 | sed 's/^/     /'; exit 1
fi
[ $wrote = 1 ] && [ "$vs_w" = "block same | outside same" ] && wok=1 || wok=0
[ $wok = 1 ] && say "     write works: the block holds the pattern, nothing else changed" || say "     the block changed but does not hold the full pattern"

say "5/7  erase the block again"
erased=1; wr a || erased=0
say "6/7  full read"
rd c || { say "FAILED: read after the erase, see $log. Do not restart the PC before this is understood."; exit 1; }
vs_a=$(cmpx c a); say "     against the first read: $vs_a"
case "$vs_a" in *DIFFERS*) say "STOP: something outside the test block changed. Reads are kept in $d. Do not restart the PC before this is understood."; exit 1;; esac
say "7/7  result"
if [ $wok = 1 ] && [ $erased = 1 ] && [ "$vs_a" = "block same | outside same" ]; then
  rm -f "$d/b.rom" "$d/c.rom" "$d/w.rom"
  say "RESULT: WRITABLE. Erase, write and verify work from the running system, and the chip is exactly as before."
  say "        The first read is kept as the newest backup: $d/a.rom"; exit 0
fi
[ "$vs_a" = "block same | outside same" ] || say "The test block still holds test data. Nothing reads that block, the board boots as before."
say "RESULT: NOT fully working (write ok: $wok, erase ok: $erased). See $log"; exit 1
