#!/bin/bash
# Collect everything needed to restore the board into one folder that must live on ANOTHER machine.
#   tools/make_kit.sh                 -> build/kit/b550-recovery-kit
#   tools/make_kit.sh user@host:dir   -> also copy it there and check every hash on the other side
# The dump holds this board's IDs: the folder is private (mode 700/600).
set -euo pipefail
top=$(cd "$(dirname "$0")/.." && pwd); k=$top/build/kit/b550-recovery-kit
(cd "$top/out" && sha256sum -c --quiet SHA256SUMS) && (cd "$top/dumps" && sha256sum -c --quiet SHA256SUMS) \
  && (cd "$top/official" && sha256sum -c --quiet SHA256SUMS) || { echo "a source file does not match its SHA256SUMS, kit not made"; exit 1; }
rm -rf "$top/build/kit"; mkdir -p "$k"; chmod 700 "$top/build/kit" "$k"
install -m 600 "$top/dumps/factory-F20c-live.rom" "$top/official/B550AORUSELITEV2.F20c" \
  "$top/out/b550-dual-32M.rom" "$top/tools/b550_boot.py" "$top/tools/b550_ram.py" "$top/out/b550-probe-32M.rom" "$top/out/b550-bringup-32M.rom" "$top/tools/showlog.py" "$top/tools/read_log.sh" \
  "$top/tools/read_crumbs.py" "$top/tests/regions.py" "$top/README.md" "$top/docs/install.md" "$k/"
(cd "$k" && sha256sum -- * > SHA256SUMS && chmod 600 SHA256SUMS)
echo "kit: $k ($(du -sh "$k" | cut -f1), $(ls "$k" | wc -l) files)"
dest=${1:-}; [ -n "$dest" ] || exit 0
host=${dest%%:*}; dir=${dest#*:}
ssh "$host" "mkdir -p '$dir' && chmod 700 '$dir'"
rsync -a --no-owner --no-group --delete --chmod=D700,F600 "$k/" "$dest/"
ssh "$host" "cd '$dir' && sha256sum -c --quiet SHA256SUMS && echo \"copy on \$(hostname) verified: \$(ls | wc -l) files in $dir\""
