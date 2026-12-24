#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Start coreboot in the board emulator, then go on from its jump to the UEFI payload on 32 real CPU
# threads: UEFI payload, GRUB from the (modelled) NVMe drive, the host's own Linux kernel, power off.
#   tests/board_linux.sh [IMAGE]        ~3 minutes, of which 100 s are the emulator
#   REUSE=1 tests/board_linux.sh        use the state saved by the last run (~15 s)
#   PAYLOAD=U                           with the UEFI below GRUB instead of GRUB alone
#   DIR=dir                             work there instead of build/board
#   SMI=model                           do not run coreboot's SMM handler, only imitate it
cd "$(dirname "$0")/.." || exit 1
img=${1:-out/b550-dual-32M.rom}; B=${DIR:-build/board}; H=$B/handoff; mkdir -p $B/initrd; umask 077
command -v cpio > /dev/null || { echo "missing: cpio"; exit 1; }
gcc -O2 -w -o build/board_kvm tests/board_kvm.c -lpthread || exit 1
gcc -O2 -w -static -o $B/initrd/init tests/board_init.c || exit 1
K=/usr/lib/modules/$(uname -r)
for m in i2c-smbus nvme-keyring nvme-auth nvme-core nvme acpi-cpufreq k10temp i2c-piix4; do f=$(find $K/kernel -name "$m.ko.zst" | head -1); [ -n "$f" ] && cp -f "$f" $B/initrd/; done
(cd $B/initrd && find . | cpio -o -H newc --quiet) > $B/initrd.img
cp --reflink=auto build/q35/test/disk.img $B/disk.img
cat > $B/grub.cfg <<EOT
set timeout=0
menuentry linux {
  linux /vmlinuz console=ttyS0,115200 rdinit=/init panic=-1 iommu=pt intremap=off ignore_loglevel ${CMDLINE:-}
  initrd /initrd
}
EOT
for f in "grub.cfg grub/grub.cfg" "initrd.img initrd"; do set -- $f; mcopy -o -i "$B/disk.img@@1M" $B/$1 ::/$2 || exit 1; done
mcopy -o -i "$B/disk.img@@1M" $K/vmlinuz ::/vmlinuz || exit 1
if [ -z "$REUSE" ]; then
  rm -rf $H; nice tools/venv/bin/python emu/emu.py "$img" --max-seconds 170 --arm 2 --payload "$PAYLOAD" --handoff $H > $B/emu.out 2>&1
  grep -aq 'handed over' $B/emu.out || { echo "coreboot did not reach the payload, see $B/emu.out"; exit 1; }
fi
[ "${SMI:-real}" = real ] && export NOCET=1    # KVM cannot leave SMM with shadow stacks on
nice build/board_kvm $H $B/disk.img seconds=${SECONDS_MAX:-60} smi=${SMI:-real} cpus=${CPUS:-32} trace=$B/trace.txt > $B/out.txt 2>&1; r=$?
bad=0; want() { if grep -aqE "$2" $B/out.txt; then echo "ok    $1"; else echo "FAIL  $1"; bad=1; fi; }
want "Linux started"                    'LINUX-UP'
want "all $((${CPUS:-32})) threads online" "cpu/online: 0-$((${CPUS:-32}-1))\b"
[ "$PAYLOAD" = U ] && want "64-bit UEFI runtime"              'fw_platform_size: 64'
want "board name from our SMBIOS"       'board_name: B550 AORUS ELITE V2'
want "Linux read the NVMe drive"        'NVME-READ 1048576 bytes'
want "RAM setting bytes in CMOS untouched"  'CMOS 00-df unchanged, RAM bytes 04-07: 0f 00 5a a5'
n=$(grep -acE 'DIMM [0-9]: 16384 MB, speed [0-9]+, configured 3200 MT/s, part CMW32GX4M2E3200C16' $B/out.txt); [ $n = 4 ] && echo "ok    Linux sees 4 x 16 GB at 3200 MT/s" || { echo "FAIL  Linux sees $n of 4 RAM sticks right"; bad=1; }
  want "graphics card: 16 GB window above the RAM"  'GPU 0000:06:00.0 BAR1 7f800000000-7fbffffffff'
  want "CPU performance values of this CPU"        'CPPC cpu0 236 111 57 19'
  want "and for the last thread"                   'CPPC cpu31 196 111 57 19'
  want "Linux drives the clocks through CPPC"      'scaling_driver: amd-pstate'
  want "no sleep state that was never tested"       'supports S0 S4 S5\)'
  want "CPPC mailbox used"                         'CPPC mailbox open, [1-9][0-9]* reads, [1-9][0-9]* writes'
want "suspend means s2idle, never S3"         'mem_sleep: \[s2idle\]'
want "test system reached its end"      'TEST-DONE'
if [ "${SMI:-real}" = real ]; then want "coreboot's SMM handler ran on every thread" "SMI commands [1-9][0-9]*, SMIs taken $((${CPUS:-32}))\b"; grep -q 'SCI_EN -> 1' $B/trace.txt && echo 'ok    and switched ACPI mode on' || { echo 'FAIL  ACPI mode stayed off'; bad=1; }; fi
[ $r = 0 ] && echo "ok    ACPI power off" || { echo "FAIL  exit code $r: $(grep -a board_kvm $B/out.txt | head -3)"; bad=1; }
for w in 'ACPI Error' 'ACPI BIOS Error' 'Firmware Bug' 'FW_BUG' 'Call Trace' "can't claim" 'AE_[A-Z_]+'; do n=$(grep -acE "$w" $B/out.txt); [ $n = 0 ] || { echo "look  $n x $w"; }; done
exit $bad
