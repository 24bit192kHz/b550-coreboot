#!/bin/bash
# Test the bring-up image's SeaBIOS payload (same binary, with the inherited xHCI patch) in QEMU,
# an emulator this project did not write. Three runs in parallel:
#   usb     boots a USB stick on an xHCI controller             -> the boot sector prints USB-BOOT-OK
#   wait    no disk, with etc/boot-fail-wait as in our image    -> must still be waiting after 75 s
#   control no disk, without that file                          -> must reboot by itself (proves the test)
# QEMU reports the 5950X signature (family 25, model 33, stepping 2), because the inherited patch
# switches its timer-interrupt handling on for exactly that CPU; so the path the real board takes runs.
# The coreboot around it is the same tree built for QEMU's q35 machine (build/qemu, made here).
cd "$(dirname "$0")/.." || exit 1
top=$PWD; Q=build/qemu; T=$Q/test; CBFS=build/bringup/util/cbfstool/cbfstool
elf=src/cb-ms7c02/payloads/external/SeaBIOS/seabios/out/bios.bin.elf
[ -f $elf ] && [ -x $CBFS ] || { echo "run ./build.sh bringup first"; exit 1; }
rm -rf $T; mkdir -p $T
if ! cmp -s $elf $Q/seabios-bringup.elf || [ ! -f $Q/obj/coreboot.rom ]; then
  cp $elf $Q/seabios-bringup.elf
  printf 'CONFIG_VENDOR_EMULATION=y\nCONFIG_BOARD_EMULATION_QEMU_X86_Q35=y\nCONFIG_PAYLOAD_ELF=y\nCONFIG_PAYLOAD_FILE="%s"\n' "$top/$Q/seabios-bringup.elf" > $Q/q35.config
  m=(nice -n 10 make -C src/cb-ms7c02 obj="$top/$Q/obj" objutil="$top/$Q/util" DOTCONFIG="$top/$Q/config" UPDATED_SUBMODULES=1)
  "${m[@]}" defconfig KBUILD_DEFCONFIG="$top/$Q/q35.config" > $Q/defconfig.log 2>&1 && "${m[@]}" -j8 > $Q/build.log 2>&1 || { echo "QEMU image build failed, see $Q/build.log"; exit 1; }
  echo "built the QEMU image around the current SeaBIOS payload"
fi
cp $Q/obj/coreboot.rom $T/plain.rom; cp $Q/obj/coreboot.rom $T/wait.rom
$CBFS $T/wait.rom add-int -i 0xffffffff -n etc/boot-fail-wait > /dev/null || exit 1
# 8 MiB stick whose boot sector writes a marker to QEMU's debug port 0xe9 and halts
python3 -I - $T/stick.img <<'PY'
import sys
msg = b'USB-BOOT-OK\n\0'
code = bytes([0xbe, 0x0f, 0x7c, 0xac, 0x84, 0xc0, 0x74, 0x04, 0xe6, 0xe9, 0xeb, 0xf7, 0xf4, 0xeb, 0xfd]) + msg
mbr = code.ljust(446, b'\0') + bytes([0x80, 0, 2, 0, 0x0c, 0xfe, 0xff, 0xff, 1, 0, 0, 0, 0xff, 0x3f, 0, 0]) + bytes(48) + b'\x55\xaa'
open(sys.argv[1], 'wb').write(mbr + bytes((8 << 20) - 512))
PY
q() { rom=$1; name=$2; secs=$3; shift 3
  timeout $secs qemu-system-x86_64 -M q35 -cpu qemu64,family=25,model=33,stepping=2 -m 512 -display none -no-reboot -bios $rom \
    -serial file:$T/$name.serial -debugcon file:$T/$name.debug -device qemu-xhci,id=xhci "$@" > $T/$name.out 2>&1
  echo $? > $T/$name.exit; }
q $T/wait.rom usb 40 -drive if=none,id=stick,format=raw,file=$T/stick.img -device usb-storage,bus=xhci.0,drive=stick &
q $T/wait.rom wait 75 &
q $T/plain.rom control 75 &
wait
bad=0
grep -aq 'USB-BOOT-OK' $T/usb.debug && echo "usb     PASS: SeaBIOS booted the USB stick through xHCI" || { echo "usb     FAIL: no boot marker"; bad=1; }
[ "$(cat $T/wait.exit)" = 124 ] && echo "wait    PASS: no disk, still waiting after 75 s" || { echo "wait    FAIL: QEMU ended with $(cat $T/wait.exit)"; bad=1; }
[ "$(cat $T/control.exit)" = 0 ] && echo "control PASS: without the file SeaBIOS reboots after 60 s" || { echo "control FAIL: ended with $(cat $T/control.exit), the wait test proves nothing"; bad=1; }
exit $bad
