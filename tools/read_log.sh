#!/bin/bash
# Read only the coreboot log area of the BIOS chip with an external programmer and print it.
# The area is 512 KiB of the 32 MiB chip, so a hand-held pogo probe has to sit still for seconds
# instead of minutes. Reads twice and compares. It never writes or erases.
#
#   tools/read_log.sh                                              CH341A + 1.8 V adapter (default)
#   tools/read_log.sh --bringup ...                                the log of the older bring-up image (another place)
#   tools/read_log.sh linux_spi:dev=/dev/spidev0.0,spispeed=4000   Raspberry Pi
#
# The PC must be off at the wall. Each read is kept (dumps/logs/ here, logs/ in the recovery kit).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); first=0xa10; count=128
if [ "${1:-}" = --bringup ]; then first=0x1a41; count=127; shift; fi
prog=${1:-ch341a_spi}; FLASHROM=${FLASHROM:-flashrom}
# in the project the reads go to dumps/logs, in the recovery kit (all files in one folder) to logs/ beside this script
if [ -d "$here/../dumps" ]; then out=$(cd "$here/.." && pwd)/dumps/logs; else out=$here/logs; fi; out=${B550_LOG_DIR:-$out}
die() { echo "FAILED: $*" >&2; exit 2; }
chip=(-c "${B550_CHIP:-MX25U25643G}"); case $prog in dummy:*) chip=() ;; esac
mkdir -p "$out"; chmod 700 "$out"; stamp=$(date +%Y%m%d-%H%M%S); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
printf '%08x:%08x log\n' $((first * 4096)) $(((first + count) * 4096 - 1)) > "$t/layout"
for n in a b; do
  "$FLASHROM" -p "$prog" "${chip[@]}" -l "$t/layout" -i log -r "$t/$n.rom" > "$t/$n.txt" 2>&1 \
    || { tail -5 "$t/$n.txt" >&2; die "read $n did not work: check that the probe sits flat, pin 1 on the white triangle"; }
  [ "$(stat -c %s "$t/$n.rom")" = 33554432 ] || die "the chip is not 32 MiB"
  dd if="$t/$n.rom" of="$t/$n.bin" bs=4096 skip=$((first)) count=$count status=none
done
cmp -s "$t/a.bin" "$t/b.bin" || die "the two reads differ: the probe moved or has bad contact, nothing was kept"
[ -n "$(tr -d '\000' < "$t/a.bin" | head -c 1)" ] || die "the read is all zeros: no contact"
install -m 600 "$t/a.bin" "$out/log-$stamp.bin"
echo "two equal reads, kept as $out/log-$stamp.bin" >&2
python3 "$here/showlog.py" "$out/log-$stamp.bin"
