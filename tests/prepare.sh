#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build the small test programs and the disk image that tests/round.sh uses. Run it after ./setup.sh.
set -euo pipefail
cd "$(dirname "$0")/.."; dual=src/coreboot/src/mainboard/gigabyte/b550_aorus_elite_v2/dual; mkdir -p build build/q35/test
gcc -O2 -shared -fPIC -o emu/cpuid.so emu/cpuid.c
gcc -O1 -w -D_GNU_SOURCE -DDUAL '-D__weak=__attribute__((weak))' -Itests/stub -I$dual -DCONFIG_BOOT_DEVICE_SPI_FLASH_BUS=0 -DCONFIG_CONSOLE_SPI_FLASH_BUFFER_SIZE=0x80000 \
  -o build/flash_log_test_dual tests/flash_log_test.c $dual/flash_log.c
gcc -O1 -w -DB550_INSTALL -o build/dual_fence_test tests/dual_fence_test.c
gcc -O1 -w -o build/fence_test tests/fence_test.c
# a drive as the PC has it: GPT, one FAT partition, GRUB in \EFI\GRUB with its menu in /grub
d=build/q35/test/disk.img
if [ ! -s $d ] || ! mdir -i $d@@1M ::/EFI/GRUB/grubx64.efi > /dev/null 2>&1; then
  for c in grub-mkimage mformat; do command -v $c > /dev/null || { echo "no $c: install grub and mtools (only tests/board_linux.sh needs them)"; exit 0; }; done
  grub-mkimage -O x86_64-efi -p '(,gpt1)/grub' -o build/q35/test/grubx64.efi part_gpt fat normal linux configfile
  rm -f $d; truncate -s 200M $d; printf 'label: gpt\nstart=2048, size=405504, type=U\n' | sfdisk -q $d
  mformat -i $d@@1M -T 405504 -F ::; mmd -i $d@@1M ::/EFI ::/EFI/GRUB ::/grub; mcopy -i $d@@1M build/q35/test/grubx64.efi ::/EFI/GRUB/grubx64.efi
fi
echo "ready: tests/round.sh a build/round"
