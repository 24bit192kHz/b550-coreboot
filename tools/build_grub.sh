#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build the plain GRUB payload (GRUB started by coreboot, no UEFI below it) from src/grub and configs/grub-payload.cfg.
# Output: build/grub.elf. src/grub is GRUB with patches/grub-b550.patch: drivers for NVMe and USB 3, see there.
set -eo pipefail
root=$(cd "$(dirname "$0")/.." && pwd); src=$root/src/grub; b=${WS:-$root/build/grub}; out=${OUT:-$root/build/grub.elf}
export SOURCE_DATE_EPOCH=1790252472 TZ=UTC LC_ALL=C
mkdir -p "$b"; cd "$b"
[ -x "$src/configure" ] || (cd "$src" && ./autogen.sh) > autogen.log 2>&1
[ -s Makefile ] || nice "$src/configure" --with-platform=coreboot --target=i386 --disable-werror --disable-nls --disable-grub-mkfont --disable-efiemu > configure.log 2>&1
nice make -j"${JOBS:-12}" > make.log 2>&1 || { grep -m8 -iE 'error' make.log; exit 1; }
now="ext2 fat part_gpt part_msdos normal linux configfile test echo search search_fs_uuid search_fs_file sleep reboot gzio minicmd loadenv regexp all_video"
later="cbmemc nvme ahci xhci usbms usb_keyboard"
# only the modules we need, and no list of file systems: GRUB would look for every module on it
rm -rf mods; mkdir mods; cp grub-core/*.mod grub-core/*.lst grub-core/*.img grub-core/modinfo.sh mods/; : > mods/fs.lst
./grub-mkstandalone --grub-mkimage=./grub-mkimage -O i386-coreboot -d mods -o "$out" --fonts= --themes= --locales= \
    --modules="$now" --install-modules="$now $later" /boot/grub/grub.cfg="$root/configs/grub-payload.cfg"
ls -l "$out"
