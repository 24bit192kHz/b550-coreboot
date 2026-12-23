#!/bin/bash
# Build one image: ./build.sh probe | bringup | dual | dual-fast   -> out/b550-<name>-32M.rom. Never touches the flash.
#   probe, bringup   coreboot replaces the upper BIOS (external programmer only)
#   dual             the stock BIOS stays, a small switch in it can start coreboot (see hook/hook.S).
#                    Contains the board's own dump: private. Also writes the parts that change.
#   dual-fast        the same with every speed feature of the stock BIOS (B550_FAST) -> out/fast/b550-dual-32M.rom
# OBJ=dir OUT=dir build somewhere else (used to prove a from-scratch build gives the same bytes).
set -euo pipefail
name=${1:?probe, bringup, dual or dual-fast}; top=$(cd "$(dirname "$0")" && pwd); cb=$top/src/cb-ms7c02; obj=${OBJ:-$top/build/$name}
case $name in dual*) dual=1;; *) dual=;; esac
[ "$name" = dual-fast ] && out=${OUT:-$top/out/fast} || out=${OUT:-$top/out}
mkdir -p "$obj" "$out"
# Official image, not the dump: the dump's APCB holds XMP settings that need a raised DRAM voltage
tail -c 16777216 "$top/official/B550AORUSELITEV2.F20c" > "$top/build/factory-upper.bin"
if [ "$dual" ]; then
  env -u OUT flock "$top/build/.edk2.lock" "$top/tools/build_edk2.sh" > "$obj/edk2.log" 2>&1 || { tail -20 "$obj/edk2.log"; exit 1; }
  # SeaBIOS: the file the bring-up build made, with the tests it passed
  cp "$cb/payloads/external/SeaBIOS/seabios/out/bios.bin.elf" "$obj/seabios.elf" || { echo "run ./build.sh bringup first"; exit 1; }
fi
export UPDATED_SUBMODULES=1
m=(nice -n 10 make -C "$cb" obj="$obj/obj" objutil="$obj/util" DOTCONFIG="$obj/config")
rm -f "$obj/obj/build_info"   # coreboot never refreshes it, and it holds the version
"${m[@]}" defconfig KBUILD_DEFCONFIG="$top/configs/$name.config" > "$obj/defconfig.log" 2>&1
"${m[@]}" -j"${JOBS:-12}" > "$obj/build.log" 2>&1 || { grep -nE 'error|Error|\*\*\*' "$obj/build.log" | head -30; tail -5 "$obj/build.log"; exit 1; }
if [ ! "$dual" ]; then
  exec python3 -I "$top/tools/assemble.py" "$top/official/B550AORUSELITEV2.F20c" "$obj/obj/coreboot.rom" "$out/b550-$name-32M.rom"
fi
umask 077
t=$obj/obj/util/cbfstool/cbfstool; [ -x "$t" ] || t=$obj/util/cbfstool/cbfstool
cp "$obj/obj/coreboot.rom" "$obj/full.rom"
"$t" "$obj/full.rom" add-payload -n fallback/seabios -f "$obj/seabios.elf" -c LZMA
"$t" "$obj/full.rom" add-int -i 0xffffffff -n etc/boot-fail-wait
"$t" "$obj/full.rom" print > "$obj/cbfs.txt"; cat "$obj/cbfs.txt"
(cd "$obj" && gcc -m32 -c -o hook.o "$top/hook/hook.S" && ld -m elf_i386 -Ttext=0xa000 -e hook_start -o hook.elf hook.o && objcopy -O binary -j .text hook.elf hook.bin)
# Gigabyte's packer is a zlib that ends some blocks early. With that rule put back we get their file bit for bit.
z=$obj/zlib; mkdir -p "$z/contrib/puff"; cp "$top"/src/zlib-1.3.1/*.[ch] "$z/"; cp "$top"/src/zlib-1.3.1/contrib/puff/puff.[ch] "$z/contrib/puff/"
patch -s -d "$z" -p1 < "$top/tools/zlib-1.3.1-gigabyte.patch"
gcc -O2 -w -I"$z" -o "$obj/amdz" "$top/tools/amdz.c" "$z"/{adler32,crc32,deflate,trees,zutil,inflate,inffast,inftrees,uncompr}.c "$z/contrib/puff/puff.c"
python3 -I "$top/tools/make_dual.py" "$top/dumps/factory-F20c-live.rom" "$obj/full.rom" "$obj/hook.bin" "$obj/amdz" "$out"
# the hash list next to the images: replace only our lines
(cd "$out" && touch SHA256SUMS && grep -v ' b550-dual-32M.rom$\| dual-switch.bin$\| dual-coreboot.bin$' SHA256SUMS > .sums || true; cd "$out" && sha256sum b550-dual-32M.rom dual-switch.bin dual-coreboot.bin >> .sums && mv .sums SHA256SUMS)
