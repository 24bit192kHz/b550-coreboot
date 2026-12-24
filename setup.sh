#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Fetch the sources at the tested versions, patch them, build the tools. Run it as a normal user; it can be run again.
# Everything stays in this folder. Downloads about 3 GB.
#   COREBOOT_URL=...   another place for the coreboot tree, for example your own clone
#   XGCC=dir           use the cross compiler of another coreboot tree (its util/crossgcc/xgcc) instead of building one
set -euo pipefail
cd "$(dirname "$0")"; top=$PWD; jobs=${JOBS:-$(nproc)}
mkdir -p src build re out tools/bin; mkdir -p -m 700 dumps official
need() { command -v "$1" > /dev/null || { echo "missing: $1"; exit 1; }; }
for c in git gcc g++ make meson ninja pkg-config nasm iasl patch curl python3 autoconf automake autopoint gettext bison flex; do need $c; done
pkg-config --exists libpci || { echo "missing: the headers of libpci (package pciutils, pciutils-devel or libpci-dev)"; exit 1; }

tree() { # folder, url, commit, submodules ("all", "none" or paths), patches: a clean checkout with our patches on top
  local d=src/$1 url=$2 c=$3 sub=$4; shift 4
  local want; want="$c $(for p in "$@"; do sha256sum < "$top/patches/$p"; done)"
  [ "$(cat "$d/.git/tested" 2>/dev/null)" = "$want" ] && return
  [ -d "$d/.git" ] || git clone "$url" "$d"
  if [ -e "$d/.git/tested" ] && [ $# = 0 ] && ! git -C "$d" diff --quiet --ignore-submodules HEAD; then
    echo "$d has changes of your own, and this version needs another commit of it. Save them first:"
    echo "  git -C $d diff > my-changes.diff && git -C $d checkout . && ./setup.sh && git -C $d apply ../../my-changes.diff"; exit 1; fi
  git -C "$d" cat-file -e "$c" 2>/dev/null || git -C "$d" fetch origin
  git -C "$d" checkout -q --force "$c"; git -C "$d" clean -qfd
  case $sub in all) git -C "$d" submodule update --init --checkout;; none) ;; *) git -C "$d" submodule update --init --checkout $sub;; esac
  for p in "$@"; do git -C "$d" apply --whitespace=nowarn "$top/patches/$p"; done
  echo "$want" > "$d/.git/tested"
}
# The branch "board" of the fork: coreboot, the port, and the start next to the vendor BIOS
tree coreboot "${COREBOOT_URL:-https://github.com/24bit192kHz/coreboot.git}" 418462342b 3rdparty/vboot
tree grub https://git.savannah.gnu.org/git/grub.git b07cc37ca64fe99260884e7325abc333374e098b none grub-b550.patch
tree edk2 https://github.com/mrchromebox/edk2 6c14abf865e093452edc775651df61775bf99c9f all edk2-b550.patch
[ -x src/grub/configure ] || (cd src/grub && ./bootstrap) > build/grub-bootstrap.log 2>&1 || { tail -5 build/grub-bootstrap.log; exit 1; }
if [ -n "${XGCC:-}" ]; then ln -sfn "$(cd "$XGCC" && pwd)" src/coreboot/util/crossgcc/xgcc
elif [ ! -x src/coreboot/util/crossgcc/xgcc/bin/i386-elf-gcc ]; then make -C src/coreboot crossgcc-i386 CPUS="$jobs"; fi

if [ ! -d src/zlib-1.3.1 ]; then
  curl -fL -o build/zlib.tar.gz https://zlib.net/fossils/zlib-1.3.1.tar.gz
  echo "9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23  build/zlib.tar.gz" | sha256sum -c
  tar -C src -xf build/zlib.tar.gz
fi

# Four flashrom builds that can do less than the original, see docs/this-board.md
flashrom() { # name, patch, extra meson options
  local n=$1 p=$2 d=build/flashrom-$1; shift 2
  [ -x "tools/bin/flashrom-$n" ] && return
  [ -d src/flashrom ] || git clone --depth 1 -b v1.8.0 https://github.com/flashrom/flashrom src/flashrom
  rm -rf "$d"; mkdir -p "$d"; git -C src/flashrom archive HEAD | tar -C "$d" -xf -
  patch -s -d "$d" -p1 < "tools/flashrom-1.8.0-$p.patch"
  { meson setup "$d/b" "$d" -Dprogrammer=internal,dummy -Ddefault_library=static "$@" && ninja -C "$d/b"; } > "$d.log" 2>&1 || { tail -15 "$d.log"; exit 1; }
  install -m 755 "$d/b/flashrom" "tools/bin/flashrom-$n"
}
flashrom readonly readonly
flashrom testblock testblock
flashrom cb dual
flashrom install dual -Dc_args=-DB550_INSTALL
(cd tools/bin && sha256sum flashrom-* > SHA256SUMS)

[ -x tools/venv/bin/python ] || { python3 -m venv tools/venv; tools/venv/bin/pip -q install unicorn==2.1.4 capstone==5.0.9; }

if [ -s dumps/factory-F20c-live.rom ]; then
  python3 -I - << 'P'
import struct, zlib
b = open('dumps/factory-F20c-live.rom', 'rb').read(); o = 0x1e42000
assert len(b) == 1 << 25, 'the backup must have 32 MiB'
open('re/reset-image-0x62.bin', 'wb').write(zlib.decompress(b[o + 0x100:o + 0x100 + struct.unpack_from('<I', b, o + 0x14)[0]]))
P
  chmod 600 re/reset-image-0x62.bin; echo "ready"
else
  echo "ready, but dumps/factory-F20c-live.rom is missing: docs/this-board.md, step 3. Only needed for ./build.sh dual"
fi
