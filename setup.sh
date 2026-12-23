#!/bin/bash
# Fetch the sources at the tested versions, patch them, build the tools. Run it as a normal user; it can be run again.
# Everything stays in this folder. Downloads about 3 GB.
set -euo pipefail
cd "$(dirname "$0")"; top=$PWD; jobs=${JOBS:-$(nproc)}
mkdir -p src build re out tools/bin; mkdir -p -m 700 dumps official
need() { command -v "$1" > /dev/null || { echo "missing: $1"; exit 1; }; }
for c in git gcc make meson ninja nasm iasl patch curl python3; do need $c; done

tree() { # folder, url, commit, patches: a clean checkout with our patches on top
  local d=src/$1 url=$2 c=$3; shift 3
  [ -e "$d/.patched" ] && return
  [ -d "$d/.git" ] || git clone "$url" "$d"
  git -C "$d" checkout -q --force "$c"; git -C "$d" clean -qfd
  git -C "$d" submodule update --init --checkout
  for p in "$@"; do git -C "$d" apply --whitespace=nowarn "$top/patches/$p"; done
  touch "$d/.patched"; echo "/.patched" >> "$d/.git/info/exclude"
}
tree cb-ms7c02 https://github.com/Knogle/coreboot.git 2e991a0923cf6dfe61769362fc0121090e88457f coreboot-1-board.patch coreboot-2-dual.patch
tree edk2-mrc https://github.com/mrchromebox/edk2 6c14abf865e093452edc775651df61775bf99c9f edk2-b550.patch
[ -x src/cb-ms7c02/util/crossgcc/xgcc/bin/i386-elf-gcc ] || make -C src/cb-ms7c02 crossgcc-i386 CPUS="$jobs"

if [ ! -d src/zlib-1.3.1 ]; then
  curl -fL -o build/zlib.tar.gz https://zlib.net/fossils/zlib-1.3.1.tar.gz
  echo "9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23  build/zlib.tar.gz" | sha256sum -c
  tar -C src -xf build/zlib.tar.gz
fi

# Four flashrom builds that can do less than the original, see docs/install.md
flashrom() { # name, patch, extra meson options
  local n=$1 p=$2 d=build/flashrom-$1; shift 2
  [ -x "tools/bin/flashrom-$n" ] && return
  [ -d src/flashrom ] || git clone --depth 1 -b v1.8.0 https://github.com/flashrom/flashrom src/flashrom
  rm -rf "$d"; mkdir -p "$d"; git -C src/flashrom archive HEAD | tar -C "$d" -xf -
  patch -s -d "$d" -p1 < "tools/flashrom-1.8.0-$p.patch"
  meson setup "$d/b" "$d" -Dprogrammer=internal,dummy -Ddefault_library=static "$@" > /dev/null
  ninja -C "$d/b" > /dev/null; install -m 755 "$d/b/flashrom" "tools/bin/flashrom-$n"
}
flashrom readonly readonly
flashrom testblock testblock
flashrom cb dual
flashrom install dual -Dc_args=-DB550_INSTALL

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
  echo "ready, but dumps/factory-F20c-live.rom is missing: docs/build.md, step 3"
fi
