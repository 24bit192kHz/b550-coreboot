#!/bin/bash
# Test tools/read_log.sh without hardware: flashrom's emulated 32 MiB chip (a file) holds a known log.
cd "$(dirname "$0")/.." || exit 1
top=$PWD; T=$(mktemp -d "$top/build/readlogtest.XXXXXX"); bad=0	# own folder: careful and fast run side by side
one() { # image, first byte of the log, byte after it, size, options
echo "== $1"; mkdir -p "$T/logs"; img=$1; lo=$2; hi=$3; size=$4; opt=$5
chip=$T/chip.bin; install -m 600 "$img" "$chip"
dummy="dummy:emulate=VARIABLE_SIZE,size=33554432,image=$chip"
check() { if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1 (got '$2', wanted '$3')"; bad=1; fi; }
out=$(B550_LOG_DIR=$T/logs tools/read_log.sh $opt "$dummy" 2>/dev/null); check "empty log area" "$out" "no log: coreboot did not reach its console"
printf 'coreboot-TEST line 1\nline 2\n' | dd of="$chip" bs=1 seek=$((lo)) conv=notrunc status=none
printf 'last' | dd of="$chip" bs=1 seek=$((hi - 4)) conv=notrunc status=none
before=$(sha256sum "$chip" | cut -d' ' -f1)
out=$(B550_LOG_DIR=$T/logs tools/read_log.sh $opt "$dummy" 2>/dev/null); check "log is printed, first to last byte" "$out" "$(printf 'coreboot-TEST line 1\nline 2\nlast')"
check "full readback gives the same text" "$(python3 tools/showlog.py "$chip")" "$out"
check "chip untouched" "$(sha256sum "$chip" | cut -d' ' -f1)" "$before"
check "kept file has the size of the area, private" "$(stat -c '%s %a' "$(ls "$T"/logs/log-*.bin | tail -1)")" "$size 600"
cat > "$T/flaky" <<'F'
#!/bin/bash
while [ $# -gt 0 ]; do [ "$1" = -r ] && f=$2; shift; done
head -c 33554432 /dev/urandom > "$f"
F
chmod +x "$T/flaky"; n=$(ls "$T/logs" | wc -l)
out=$(FLASHROM=$T/flaky B550_LOG_DIR=$T/logs tools/read_log.sh $opt "$dummy" 2>&1); check "differing reads are refused" "$?" 2
check "nothing kept from the bad read" "$(ls "$T/logs" | wc -l)" "$n"
out=$(FLASHROM=/bin/false B550_LOG_DIR=$T/logs tools/read_log.sh $opt "$dummy" 2>&1); check "failed read is reported" "$?" 2
rm -rf "$T"; }
one out/b550-bringup-32M.rom 0x1a41000 0x1ac0000 520192 --bringup
one "${B550_DUAL:-out/b550-dual-32M.rom}" 0xa10000 0xa90000 524288 ""
[ $bad = 0 ] && echo "ALL PASS" || { echo "SOME FAILED"; exit 1; }
