#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Boot an image in the emulator: once normally, once per injected fault, once per
# way of answering registers nobody has a value for, and once with the FCH registers and
# the fan chip empty as after a power loss, and that again with a CPU sensor that never answers.
# DIR=dir puts the results there instead of build/emu.
# ONLY="logfull ok" emu/faults.sh IMAGE   runs these again and checks all 20; results older than the image do not count.
cd "$(dirname "$0")/.." || exit 1
R=${DIR:-build/emu}; IMG=${1:-out/b550-dual-32M.rom}; S=${2:-400}
F="smu-dead smu-reject dxio-stuck nolink noapob logfull spi-dead usbfw usbdead nowatch novrm ucode-once ucode-dead"
U="live ones rnd1 rnd2"
mkdir -p $R
want() { case " ${ONLY:-$1} " in *" $1 "*) return 0;; esac; return 1; }
for x in ok cold notemp nopump always $F $U; do want $x && rm -f $R/{,f-,u-}$x.{log,out,json}; done   # an old log must not count as a pass
case $IMG in *dual*) ARGS="--arm 2";; esac     # through the boot switch, GRUB is the payload
run() { local t=$SECONDS; nice tools/venv/bin/python emu/emu.py "$IMG" --max-seconds "$S" $ARGS "$@"; echo "real time $((SECONDS - t)) s"; }
# would a write to the RAM settings be seen at all?
run --fault ramwrite --max-seconds 30 > $R/ramwrite.out 2>&1 &
# no menu on any drive: GRUB waits 30 s and restarts the board (a dead SMU makes the emulated clock run fast)
GRUB_RESTART=1 run --fault smu-dead > $R/restart.out 2>&1 &
want ok && run --log $R/ok.log --ram $R/ram.bin > $R/ok.out 2>&1 &
for f in $F; do want $f && run --fault $f --log $R/f-$f.log > $R/f-$f.out 2>&1 & done
for u in $U; do want $u && run --unknown $u --log $R/u-$u.log > $R/u-$u.out 2>&1 & done
want cold && run --cold-fch --log $R/cold.log > $R/cold.out 2>&1 &
want always && run --arm 3 --log $R/f-always.log > $R/f-always.out 2>&1 &
want notemp && run --cold-fch --fault notemp --log $R/f-notemp.log > $R/f-notemp.out 2>&1 &
want nopump && run --cold-fch --fault nopump --log $R/f-nopump.log > $R/f-nopump.out 2>&1 &
wait
bad=0
# control register and off, start, full, duty, slope, smooth of the five fans; then what starts the chip and its CPU sensor
CURVES='d0 00145a750000 | d0 000001000000 | d0 001464680000 | 40 00143cff0000 | d0 000001000000 main 01 77 c3 sensors 18 bank2 02 pump on'
COLD_CURVES='d0 00145a750000 | d0 000001000000 | d0 001464680000 | 40 000000ff0000 | d0 000001000000 main 19 77 c0 sensors 18 bank2 02 pump on'
# the graphics card of the PC that baseline/ is from
CARD=$(python3 -I - baseline/lspci-xxxx.txt <<'P'
import re, sys
for b in open(sys.argv[1]).read().split("\n\n"):
    h = re.search(r"^00: (..) (..) (..) (..)", b, re.M)
    if h and "VGA compatible" in b.split("\n")[0]: print("%s%s/%s%s" % (h[2], h[1], h[4], h[3])); break
P
)
M=src/coreboot/src/mainboard/gigabyte/b550_aorus_elite_v2/dual/Makefile.mk; PUMP=1; [ -f $M ] && ! grep -q "pump.c" $M && PUMP=    # built without the pump check?
EMPTY='00 000000000000 | 00 000000000000 | 00 000000000000 | 00 000000000000 | 00 000000000000 main 18 77 40 sensors 00 bank2 00 pump'
if grep -aq '^\[CMOSW\] 0x4 = 0x3f' $R/ramwrite.out && grep -aq '^\[SMBUSW\] WRITE 0x15 register 1 = 0x3f' $R/ramwrite.out && grep -aq '^\[FANW\] 0x15 = 0x0' $R/ramwrite.out
then echo "a bad write to the RAM or fan settings is seen"; else echo "THE RAM AND FAN SETTINGS CHECK DOES NOT WORK"; bad=1; fi
if grep -aq '^\[STOP\] board reset through 0xcf9' $R/restart.out; then echo "GRUB without a menu restarts the board"; else echo "GRUB DOES NOT RESTART THE BOARD: $(grep -aE '^\[(STOP|FAULT)' $R/restart.out | head -1)"; bad=1; failed=" restart"; fi
for f in ok $F $U cold notemp nopump always; do
  all=$((bad | ${all:-0})); bad=0
  p=$R/f-$f; case " $U " in *" $f "*) p=$R/u-$f;; esac
  [ $f = ok ] && p=$R/ok; [ $f = cold ] && p=$R/cold
  printf '%-11s ' $f
  [ $p.out -nt "$IMG" ] || { printf 'OLD OR MISSING RESULT | '; bad=1; }
  # a refused microcode load is an exception that stops the start: then the hang guard has to be running already
  case $f in ucode-*)
    grep -aq 'Unexpected Exception' $p.log && grep -aq '| hang guard: 240 s$' $p.out && grep -aq ', 0 rule violations' $p.out && echo 'stopped, the hang guard brings stock back' || { echo 'REFUSED MICROCODE NOT CAUGHT'; failed="$failed $f"; all=1; }
    continue;;
  esac
  # the emulator stops with this reason once the payload has tried every boot device
  if grep -aqE 'SeaBIOS is idle: no bootable device|GRUB is idle: no menu on any drive' $p.out
  then printf 'payload ran to the end | '; else printf 'NO PAYLOAD | '; bad=1; fi
  grep -aq "threads: {'halted': 31} \[\]" $p.out || { printf 'THREADS NOT PARKED | '; bad=1; }
  # microcode: from RAM, once per core; a refused load is reported and tried again, 3 times at most, and never stops the start
  case $f in
    *) m='16 loads done by 16 cores, 0 refused [], from RAM';;
  esac
  grep -aqF "microcode: $m" $p.out || { printf 'MICROCODE WRONG | '; bad=1; }
  grep -aq 'Unexpected Exception' $p.log 2>/dev/null && { printf 'EXCEPTION | '; bad=1; }
  grep -aq ', 0 rule violations' $p.out || { printf 'FLASH RULE BROKEN | '; bad=1; }
  grep -aqE '^addresses: [1-9][0-9]* memory BARs in use, 0 problems' $p.out || { printf 'PCI ADDRESSES WRONG | '; bad=1; }
  grep -aq 'SMU did not complete the read' $p.log 2>/dev/null && { printf 'CPPC DOORBELL LOST | '; bad=1; }
  grep -aqE 'CMOSW|SMBUSW' $p.out && { printf 'RAM SETTINGS TOUCHED | '; bad=1; }
  # the board's start watch gets its answer; the hang guard runs in a single test start, not in the "always" mode
  case $f in nowatch) w='NOT answered';; *) w=answered;; esac
  case $f in always) g=off;; *) g='240 s';; esac
  grep -aq "^SMI path: open" $p.out || { printf "SMI PATH CLOSED | "; bad=1; }
  grep -aq "^start watch: $w.*| hang guard: $g\$" $p.out || { printf 'START WATCH OR HANG GUARD WRONG | '; bad=1; }
  # the chipset's USB firmware: reported as running, or what is wrong
  case $f in
    logfull|spi-dead|nolink|smu-dead|smu-reject|dxio-stuck) u=;;	# no log, or no link to the chipset
    usbfw|usbdead) u='chipset firmware failed after';;
    *) u='chipset firmware runs after';;
  esac
  [ -z "$u" ] || grep -aq "$u" $p.log 2>/dev/null || { printf 'USB FIRMWARE REPORT WRONG | '; bad=1; }
  # fan chip set by the stock BIOS: settings untouched. Empty: stock's settings, or back to the empty chip (pump on) without a CPU temperature
  case $f in
    cold) grep -aqF "fans: $COLD_CURVES" $p.out || { printf 'FAN CURVES WRONG | '; bad=1; };;
    notemp) grep -aqF "fans: $EMPTY on" $p.out && grep -aq 'Fan 5: no temperature, running at full speed' $p.log || { printf 'NO SAFE FANS WITHOUT A TEMPERATURE | '; bad=1; };;
    nopump) [ -z "$PUMP" ] || { grep -aqF "fans: $EMPTY OFF" $p.out && grep -aq "The water pump doesn't turn, resetting the fan controller" $p.log; } || { printf 'STOPPED PUMP NOT SEEN | '; bad=1; };;
    *) grep -aqF "fans: $CURVES" $p.out || { printf 'FAN CURVES WRONG | '; bad=1; };;
  esac
  # CPU voltage controller: as F20c leaves it, written only where it differed, pins and page put back
  if [ $f = novrm ]; then grep -aq "Can't set up the voltage controller" $p.log || { printf 'MISSING VOLTAGE CONTROLLER NOT SEEN | '; bad=1; }
  else grep -aq '^voltage controller: 3104/0000/004e 3104/0000/007e d9070784 00000000 00000000 00000008 d0000008 page 0 pins 0 0$' $p.out && [ "$(grep -ac '^\[VRMW\]' $p.out)" = 11 ] || { printf 'VOLTAGE CONTROLLER WRONG | '; bad=1; }; fi
  # the RAM voltage chip answers with the value from CMOS
  case $f in logfull|spi-dead) ;; *) grep -aq 'RAM: voltage register 0f' $p.log || { printf 'NO RAM VOLTAGE | '; bad=1; }
    grep -aq 'RAM: training from flash, training state 05 -> 04' $p.log || { printf 'RAM TRAINING NOT CONFIRMED | '; bad=1; };; esac
  # a cold chipset shows ten ports: the unused ones must be off before the buses get their numbers
  case $f in cold|notemp|nopump) grep -aq 'PCIe ports with a device: 110$' $p.log && ! grep -aqE '03:0[0239]\.0 \[1022/43ea\] enabled' $p.log && grep -aq "\[$CARD\] enabled" $p.log && grep -aq '02:00.1 \[1022/43eb\] enabled' $p.log || { printf 'CHIPSET PORTS WRONG | '; bad=1; };; esac
  # with a full or dead log area there is no saved log to look in
  [ -z "$PUMP" ] || [ $f = logfull ] || [ $f = spi-dead ] || grep -aq 'Water pump: ' $p.log || { printf 'NO FAN REPORT | '; bad=1; }
  grep -aE 'STOP|FAULT|Traceback|Error' $p.out | head -2 | tr '\n' ' '
  grep -aoE '^flash:.*' $p.out | head -1; echo
  [ $bad = 0 ] || failed="$failed $f"
done
bad=$((bad | all))
if [ $bad = 0 ]; then echo "ALL $(echo ok $F $U cold notemp nopump always | wc -w) RUNS PASS"; else echo "FAILED:$failed   (only these again: ONLY=\"${failed# }\" DIR=$R emu/faults.sh $IMG)"; exit 1; fi
