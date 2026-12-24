#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build the UEFI payload for the B550 AORUS ELITE V2 from src/edk2.
#   tools/build_edk2.sh            RELEASE, log in the cbmem console
# Output: build/UEFIPAYLOAD.fd
#   TEST=no-timer-irq OUT=file     test build whose timer interrupt never fires (own workspace)
#   WS=dir OUT=file                build from scratch somewhere else
set -eo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
src=$root/src/edk2
ws=${WS:-$root/build/edk2-ws${TEST:+-$TEST}}
out=${OUT:-$root/build/UEFIPAYLOAD.fd}
mkdir -p "$ws/Conf"
export WORKSPACE=$ws PACKAGES_PATH=$src EDK_TOOLS_PATH=$src/BaseTools
export SOURCE_DATE_EPOCH=1790252472 TZ=UTC
cd "$ws"
[ -x "$EDK_TOOLS_PATH/Source/C/bin/GenFw" ] || make -C "$EDK_TOOLS_PATH" -j16 > "$root/build/edk2-basetools.log" 2>&1
set --
[ "$TEST" = no-timer-irq ] && set -- -D APPEND_CC_FLAGS=-DB550_TEST_NO_TIMER_IRQ
opts=("$@"); set --
source "$src/edksetup.sh" > /dev/null
# ECAM: 64 buses at 0xf8000000, as in the coreboot devicetree. The local APIC timer runs at
# 100 MHz on every Zen. APs sit in coreboot's HLT loop, so wake them with INIT-SIPI-SIPI.
nice build -a IA32 -a X64 -b RELEASE -p UefiPayloadPkg/UefiPayloadPkg.dsc -t GCC -n "${JOBS:-28}" -q \
    -D BOOTLOADER=COREBOOT -D BOOTSPLASH_IMAGE=TRUE -D CPU_TIMER_LIB_ENABLE=FALSE \
    -D TIMER_SUPPORT=LAPIC --pcd gEfiMdePkgTokenSpaceGuid.PcdFSBClock=100000000 \
    -D LOAD_OPTION_ROMS=TRUE -D PLATFORM_BOOT_TIMEOUT=0 \
    -D MAX_LOGICAL_PROCESSORS=32 -D SD_ENABLE=FALSE -D UFS_ENABLE=FALSE -D SHELL_TYPE=NONE -D PS2_MOUSE_ENABLE=FALSE \
    -D TPM_ENABLE=FALSE -D SMM_SUPPORT=FALSE -D VARIABLE_SUPPORT=EMU \
    -D SERIAL_DRIVER_ENABLE=FALSE -D DISABLE_SERIAL_TERMINAL=TRUE -D USE_CBMEM_FOR_CONSOLE=TRUE \
    --pcd gEfiMdePkgTokenSpaceGuid.PcdPciExpressBaseAddress=0xf8000000 \
    --pcd gEfiMdePkgTokenSpaceGuid.PcdPciExpressBaseSize=0x04000000 \
    --pcd gPcAtChipsetPkgTokenSpaceGuid.PcdInitialValueRtcRegisterD=0x80 \
    --pcd gUefiCpuPkgTokenSpaceGuid.PcdFirstTimeWakeUpAPsBySipi=FALSE \
    -D BUILD_ARCH=X64 -y "$ws/report.txt" "${opts[@]}"
fd=$(find "$ws/Build" -name UEFIPAYLOAD.fd | head -1)
cp "$fd" "$out"
ls -l "$out"
