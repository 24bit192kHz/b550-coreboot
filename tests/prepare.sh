#!/bin/bash
# Build the small test programs and the disk image that tests/round.sh uses. Run it after ./build.sh dual.
set -euo pipefail
cd "$(dirname "$0")/.."; cb=src/cb-ms7c02/src; mkdir -p build build/q35/test
gcc -O2 -shared -fPIC -o emu/cpuid.so emu/cpuid.c
val() { sed -n "s/^CONFIG_$1=/-DCONFIG_$1=/p" build/dual/config; }     # the settings of the real build
[ -s build/dual/config ] || { echo "run ./build.sh dual first"; exit 1; }
gcc -O1 -w -D_GNU_SOURCE -DDUAL '-D__weak=__attribute__((weak))' -Itests/stub -I$cb/soc/amd/vermeer/include \
  $(val BOOT_DEVICE_SPI_FLASH_BUS) $(val VERMEER_FLASH_LOG_BANK) $(val VERMEER_FLASH_LOG_FIXED_BASE) $(val CONSOLE_SPI_FLASH_BUFFER_SIZE) \
  -o build/flash_log_test_dual tests/flash_log_test.c $cb/soc/amd/vermeer/flash_log.c
gcc -O1 -w -DB550_INSTALL -o build/dual_fence_test tests/dual_fence_test.c
gcc -O1 -w -o build/fence_test tests/fence_test.c
d=build/q35/test/disk.img; l=${LIMINE:-/usr/share/limine/BOOTX64.EFI}
if [ ! -s $d ]; then
  [ -s "$l" ] || { echo "no limine at $l: set LIMINE=/path/BOOTX64.EFI (only tests/board_linux.sh needs it)"; exit 0; }
  truncate -s 200M $d; echo 'start=2048, type=ef' | sfdisk -q $d
  mformat -i $d@@1M -F ::; mmd -i $d@@1M ::/EFI ::/EFI/BOOT; mcopy -i $d@@1M "$l" ::/EFI/BOOT/BOOTX64.EFI
fi
echo "ready: tests/round.sh a build/round"
