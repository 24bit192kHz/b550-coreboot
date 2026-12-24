#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build an image. Never touches the flash.
#   ./build.sh dual    the vendor BIOS stays, and a small switch in it can start coreboot. This is the tested one. It is made from the
#                      backup of your own chip and contains your serial numbers: private  -> out/b550-dual-32M.rom
#   ./build.sh full    coreboot alone, with the PSP firmware from Gigabyte's file. NOBODY HAS STARTED ONE YET -> out/b550-full-32M.rom
#                      PAYLOAD=grub: GRUB without a picture instead of the UEFI
# EXTRA=file adds coreboot options, JOBS=n limits the number of compilers.
set -euo pipefail
name=${1:-}; case $name in dual|full) ;; *) sed -n '3,9s/^# \{0,1\}//p' "$0"; exit 1;; esac
top=$(cd "$(dirname "$0")" && pwd); cb=$top/src/coreboot; b=$top/build/$name; out=$top/out; export JOBS=${JOBS:-$(nproc)}
bios=$top/official/B550AORUSELITEV2.F20c
echo "c86d278a4c4527a6e51d346f240a18802c053cbc9fe1a7ca859cb6f2e47b2293  $bios" | sha256sum -c --quiet || { echo "Gigabyte's BIOS F20c is missing: docs/this-board.md, step 3"; exit 1; }
mkdir -p "$b" "$out"

# The payloads, again only when something they are made of has changed
fresh() { [ -s "$top/build/$1" ] && [ "$(cat "$top/build/$1.from" 2>/dev/null)" = "$2" ]; }
g=$(cat "$top"/{src/grub/.git/tested,patches/grub-b550.patch,configs/grub-payload.cfg,tools/build_grub.sh} | sha256sum); e=$(cat "$top"/{src/edk2/.git/tested,patches/edk2-b550.patch,tools/build_edk2.sh} | sha256sum)
fresh grub.elf "$g" || { "$top/tools/build_grub.sh" && echo "$g" > "$top/build/grub.elf.from"; }
fresh UEFIPAYLOAD.fd "$e" || { "$top/tools/build_edk2.sh" > "$top/build/edk2.log" 2>&1 && echo "$e" > "$top/build/UEFIPAYLOAD.fd.from"; } || { tail -20 "$top/build/edk2.log"; exit 1; }

{ cat "$top/configs/$name.config"
  if [ "$name" = dual ]; then tail -c 16777216 "$bios" > "$b/vendor-upper.bin"; echo "CONFIG_B550_VENDOR_IMAGE=\"$b/vendor-upper.bin\""; else echo "CONFIG_VERMEER_VENDOR_BIOS=\"$bios\""; fi
  [ -z "${EXTRA:-}" ] || cat "$EXTRA"; } > "$b/defconfig"
export UPDATED_SUBMODULES=1
m=(nice make -C "$cb" obj="$b/obj" objutil="$b/util" DOTCONFIG="$b/config")
rm -f "$b/obj/build_info"   # coreboot never refreshes it, and it holds the version
"${m[@]}" defconfig KBUILD_DEFCONFIG="$b/defconfig" > "$b/defconfig.log" 2>&1 || { tail -12 "$b/defconfig.log"; exit 1; }
"${m[@]}" -j"$JOBS" > "$b/build.log" 2>&1 || { grep -nE 'error|\*\*\*' "$b/build.log" | head -30; exit 1; }

cbfs=$b/util/cbfstool/cbfstool; cp "$b/obj/coreboot.rom" "$b/coreboot.rom"
if [ "$name" = full ]; then
  case ${PAYLOAD:-uefi} in grub) p=$top/build/grub.elf;; uefi) p=$top/build/UEFIPAYLOAD.fd;; *) echo "PAYLOAD=grub or uefi"; exit 1;; esac
  "$cbfs" "$b/coreboot.rom" add-payload -n fallback/payload -f "$p" -c LZMA; "$cbfs" "$b/coreboot.rom" print
  exec python3 -I "$top/tools/make_full.py" "$bios" "$b/coreboot.rom" "$out/b550-full-32M.rom"
fi

umask 077
"$cbfs" "$b/coreboot.rom" add-payload -n fallback/payload -f "$top/build/grub.elf" -c LZMA
"$cbfs" "$b/coreboot.rom" add-payload -n fallback/uefi -f "$top/build/UEFIPAYLOAD.fd" -c LZMA; "$cbfs" "$b/coreboot.rom" print
(cd "$b" && gcc -m32 -c -o hook.o "$top/hook/hook.S" && ld -m elf_i386 -Ttext=0xa000 -e hook_start -o hook.elf hook.o && objcopy -O binary -j .text hook.elf hook.bin)
# Gigabyte's packer is a zlib that ends some blocks early. With that rule put back we get their file bit for bit.
z=$b/zlib; mkdir -p "$z/contrib/puff"; cp "$top"/src/zlib-1.3.1/*.[ch] "$z/"; cp "$top"/src/zlib-1.3.1/contrib/puff/puff.[ch] "$z/contrib/puff/"
patch -s -d "$z" -p1 < "$top/tools/zlib-1.3.1-gigabyte.patch"
gcc -O2 -w -I"$z" -o "$b/amdz" "$top/tools/amdz.c" "$z"/{adler32,crc32,deflate,trees,zutil,inflate,inffast,inftrees,uncompr}.c "$z/contrib/puff/puff.c"
python3 -I "$top/tools/make_dual.py" "$top/dumps/factory-F20c-live.rom" "$b/coreboot.rom" "$b/hook.bin" "$b/amdz" "$out"
cd "$out" && sha256sum b550-dual-32M.rom dual-switch.bin dual-coreboot.bin > SHA256SUMS
