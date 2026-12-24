#!/bin/bash
# T480: bd.sh [OUT]   build the branch "board" as a dual image part, without payload. CLEAN=1 from scratch, EXTRA=file with more options
U=$HOME/b550/upstream; T=$U/bd; O=${1:-$U/obj-bd}; P=$HOME/b550/b550-coreboot; [ -n "$CLEAN" ] && [ -d $O/obj ] && rm -r $O/obj; mkdir -p $O; cd $T || exit 1; export UPDATED_SUBMODULES=1
cat > $O/defconfig <<'C'
CONFIG_VENDOR_GIGABYTE=y
CONFIG_BOARD_GIGABYTE_B550_AORUS_ELITE_V2=y
CONFIG_B550_DUAL=y
CONFIG_B550_CPU_TUNING=y
CONFIG_B550_VENDOR_IMAGE="$HOME/b550/b550-coreboot/build/factory-upper.bin"
CONFIG_NO_GFX_INIT=y
# CONFIG_ON_DEVICE_ROM_LOAD is not set
CONFIG_POST_IO=y
CONFIG_CONSOLE_SPI_FLASH=y
CONFIG_DEFAULT_CONSOLE_LOGLEVEL_7=y
CONFIG_PAYLOAD_NONE=y
CONFIG_LOCALVERSION="b550-up-1"
C
[ -f "$EXTRA" ] && cat "$EXTRA" >> $O/defconfig
m=(nice -n 10 make obj=$O/obj objutil=$U/objutil DOTCONFIG=$O/config XGCCPATH=$P/src/cb-ms7c02/util/crossgcc/xgcc/bin/)
"${m[@]}" defconfig KBUILD_DEFCONFIG=$O/defconfig > $O/defconfig.log 2>&1 || { tail -12 $O/defconfig.log; exit 1; }
/usr/bin/grep -nE 'warning' $O/defconfig.log | head -12
"${m[@]}" -k -j${JOBS:-8} > $O/build.log 2>&1; c=$?
/usr/bin/grep -nE 'error:|\*\*\*|undefined|No rule|Error [0-9]|warning:' $O/build.log | head -${LINES_MAX:-40}
echo "exit $c"
for s in bootblock romstage ramstage; do e=$O/obj/cbfs/fallback/$s.elf; [ -f $e ] && size $e | tail -1; done
