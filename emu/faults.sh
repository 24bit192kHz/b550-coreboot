#!/bin/bash
# Boot the bring-up image in the emulator: once normally, once per injected fault, once per
# way of answering registers nobody has a value for, and once with the FCH registers and
# the fan chip empty as after a power loss, and that again with a CPU sensor that never answers.
# DIR=dir puts the results there instead of build/emu.
# ONLY="logfull ok" emu/faults.sh IMAGE   runs these again and checks all 20; results older than the image do not count.
cd "$(dirname "$0")/.." || exit 1
R=${DIR:-build/emu}; IMG=${1:-out/b550-bringup-32M.rom}; S=${2:-400}
F="smu-dead smu-reject dxio-stuck nolink noapob logfull spi-dead usbfw usbdead nowatch novrm ucode-once ucode-dead"
U="live ones rnd1 rnd2"
mkdir -p $R
want() { case " ${ONLY:-$1} " in *" $1 "*) return 0;; esac; return 1; }
for x in ok cold notemp nopump always $F $U; do want $x && rm -f $R/{,f-,u-}$x.{log,out,json}; done   # an old log must not count as a pass
case $IMG in *dual*) ARGS="--arm 2 --payload S";; esac     # through the boot switch, SeaBIOS as payload
run() { local t=$SECONDS; nice tools/venv/bin/python emu/emu.py "$IMG" --max-seconds "$S" $ARGS "$@"; echo "real time $((SECONDS - t)) s"; }
# would a write to the RAM settings be seen at all?
run --fault ramwrite --max-seconds 30 > $R/ramwrite.out 2>&1 &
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
CURVES='d0 00145a760000 | d0 000000000000 | d0 001464690000 | c0 00143c461c00 | d0 000000000000 main 19 77 c3 sensors 18 bank2 02 pump on'
EMPTY='00 000000000000 | 00 000000000000 | 00 000000000000 | 00 000000000000 | 00 000000000000 main 18 77 40 sensors 00 bank2 00 pump'
if grep -aq '^\[CMOSW\] 0x4 = 0x3f' $R/ramwrite.out && grep -aq '^\[SMBUSW\] WRITE 0x15 register 1 = 0x3f' $R/ramwrite.out && grep -aq '^\[FANW\] 0x15 = 0x0' $R/ramwrite.out
then echo "a bad write to the RAM or fan settings is seen"; else echo "THE RAM AND FAN SETTINGS CHECK DOES NOT WORK"; bad=1; fi
for f in ok $F $U cold notemp nopump always; do
  p=$R/f-$f; case " $U " in *" $f "*) p=$R/u-$f;; esac
  [ $f = ok ] && p=$R/ok; [ $f = cold ] && p=$R/cold
  printf '%-11s ' $f
  [ $p.out -nt "$IMG" ] || { printf 'OLD OR MISSING RESULT | '; bad=1; }
  # the emulator stops with this reason once SeaBIOS has tried every boot device
  if grep -aq 'SeaBIOS is idle: no bootable device' $p.out
  then printf 'SeaBIOS ran to the end | '; else printf 'NO PAYLOAD | '; bad=1; fi
  grep -aq "threads: {'halted': 31} \[\]" $p.out || { printf 'THREADS NOT PARKED | '; bad=1; }
  # microcode: from RAM, once per core; a refused load is reported and tried again, 3 times at most, and never stops the start
  case $f in
    ucode-once) m='16 loads done by 16 cores, 15 refused [2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30], from RAM';;
    ucode-dead) m='1 loads done by 1 cores, 45 refused ';;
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
  grep -aq "^start watch: $w.*| hang guard: $g\$" $p.out || { printf 'START WATCH OR HANG GUARD WRONG | '; bad=1; }
  # the chipset's USB firmware: reported as running, or what is wrong
  case $f in
    logfull|spi-dead|nolink) u=;; usbfw) u='upload failed at USB port mask';; usbdead) u='upload failed at start of the firmware';;
    *) u='Promontory xHCI: done in ';;
  esac
  [ -z "$u" ] || grep -aq "$u" $p.log 2>/dev/null || { printf 'USB FIRMWARE REPORT WRONG | '; bad=1; }
  # fan chip set by the stock BIOS: settings untouched. Empty: stock's settings, or back to the empty chip (pump on) without a CPU temperature
  case $f in
    cold) grep -aqF "fans: $CURVES" $p.out || { printf 'FAN CURVES WRONG | '; bad=1; };;
    notemp) grep -aqF "fans: $EMPTY on" $p.out && grep -aq 'FAN: no CPU temperature' $p.log || { printf 'NO SAFE FANS WITHOUT A TEMPERATURE | '; bad=1; };;
    nopump) grep -aqF "fans: $EMPTY OFF" $p.out && grep -aq 'FAN: the water pump does not turn' $p.log || { printf 'STOPPED PUMP NOT SEEN | '; bad=1; };;
    # only the polling of the CPU temperature starts again, the settings stay
    *) [ "$(grep -a '^\[FANW\]' $p.out | cut -d' ' -f2- | tr '\n' '|')" = '0x99 = 0x99|0x9c = 0x1|0x9e = 0xf3|' ] || { printf 'FAN SETTINGS TOUCHED | '; bad=1; };;
  esac
  # CPU voltage controller: as F20c leaves it, written only where it differed, pins and page put back
  case $f in cold|notemp|nopump) n=8;; *) n=1;; esac   # ea0b is written in every start, as F20c does
  if [ $f = novrm ]; then grep -aq 'VRM: no controller' $p.log || { printf 'MISSING VOLTAGE CONTROLLER NOT SEEN | '; bad=1; }
  else grep -aq '^voltage controller: 3104/0000/004e 3104/0000/007e d9070784 00000000 00000000 00000008 d0000008 page 0 pins 0 0$' $p.out && [ "$(grep -ac '^\[VRMW\]' $p.out)" = $n ] || { printf 'VOLTAGE CONTROLLER WRONG | '; bad=1; }; fi
  # the RAM voltage chip answers with the value from CMOS
  case $f in logfull|spi-dead) ;; *) grep -aq 'RAM: voltage register 0f' $p.log || { printf 'NO RAM VOLTAGE | '; bad=1; };; esac
  # a cold chipset shows ten ports: the unused ones must be off before the buses get their numbers
  case $f in cold|notemp|nopump) grep -aq 'Chipset: ports 004 report a device without a link' $p.log && grep -aq 'Chipset: ports in use 110 .*switched off 0000 -> 2ef$' $p.log && ! grep -aqE '03:0[0239]\.0 \[1022/43ea\] enabled' $p.log && grep -aq '06:00.0 \[10de/2208\] enabled' $p.log || { printf 'CHIPSET PORTS WRONG | '; bad=1; };; esac
  # with a full or dead log area there is no saved log to look in
  [ $f = logfull ] || [ $f = spi-dead ] || grep -aq 'FAN: 5 control' $p.log || { printf 'NO FAN REPORT | '; bad=1; }
  grep -aE 'STOP|FAULT|Traceback|Error' $p.out | head -2 | tr '\n' ' '
  grep -aoE '^flash:.*' $p.out | head -1; echo
done
if [ $bad = 0 ]; then echo "ALL $(echo ok $F $U cold notemp nopump always | wc -w) RUNS PASS"; else echo "SOME RUNS FAILED"; exit 1; fi
