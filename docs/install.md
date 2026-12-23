# Install and recover

Everything below runs as root on the board, under the stock BIOS, unless it says otherwise.

## Rules

1. Two equal reads before any write. If they differ, stop.
2. Never use stock `flashrom -p internal` on this board, not even to read. Version 1.8.0 has no 4-byte addressing
   for this chipset: it switches the address mode of the chip under the running BIOS.
3. Only BIOS files for rev 1.0/1.1 (32 MiB).
4. Chip voltage is 1.8 V. A CH341A without the adapter puts 3.3 V on it.
5. Do not clear CMOS or pull the battery between a failed start and reading the marks.
6. Do not suspend while a start is armed.
7. Do not read registers in loops on the running desktop. A sweep over 597 SMN registers froze this board for two minutes.
8. Do not drive the GPIO on pin 10 of the Super I/O. Low turns off the main rails.

## Way back

Have one ready **before** the first write.

**External programmer.** The chip is a Macronix MX25U25643G in a WSON8 package next to the SYS_FAN2 header, without legs,
so a clip does not hold. Use a WSON8 pogo probe and 1.8 V. PC unplugged, battery left in.

```sh
flashrom -p ch341a_spi -c MX25U25643G -r read1.rom
flashrom -p ch341a_spi -c MX25U25643G -r read2.rom
cmp read1.rom read2.rom
flashrom -p ch341a_spi -c MX25U25643G -w factory-F20c-live.rom
```

**Q-Flash Plus.** F20c as `GIGABYTE.bin` on a FAT32 stick in the port marked BIOS, PC off but plugged in, press the button.
It works without the CPU. It resets all settings and replaces 412 bytes of board data at 0x1e40000, which only your backup has.
Not tried with the dual image in the chip.

`tools/make_kit.sh user@host:dir` puts the backup, the images and the tools on another computer. The board cannot
hold the only copy of its own recovery files.

## Install

```sh
tools/b550_boot.py mark             # do the CMOS bytes survive a restart?
reboot
tools/b550_boot.py markcheck

tools/write_test.sh --run           # writes one empty block and erases it again
tools/b550_flash.py install --plan  # shows the steps, writes nothing
tools/b550_flash.py install         # about 5 minutes
reboot                              # the stock BIOS must start as always
tools/b550_boot.py check
reboot
tools/b550_boot.py status           # must say that the image in the chip is good
```

This is the only dangerous part, because the image that the PSP boots gets replaced. The installer keeps a bootable stock
BIOS in the chip at every moment: it copies Gigabyte's image to the free end, points the six BIOS directories
at the copy one by one, rewrites the original place, and points them back. Each step is read back. One moment remains:
the rewrite of the single 4 KiB directory block this CPU uses, twice, well under a second each. If the
installer is interrupted, run it again. It continues.

## First starts

```sh
tools/start_once.sh
```

It arms coreboot for one start and restarts with a plain PCI reset. A normal restart from the stock BIOS tells the
board's start watch (see [findings](findings.md)) to expect a stock start, and it resets the board after 20 s.
coreboot answers it, but that was never shown to work on the board. Use the script.

- Black screen for 5 minutes, or anything odd: press reset. The stock BIOS starts.
- Then `tools/read_crumbs.py` and `tools/b550_flash.py log` show how far it got.
- Look at the fans first. **Pump and fans must turn before any load.** `sensors` shows them under coreboot.
- Fans that tick slowly without a picture for more than 15 s: press reset once. Still ticking: hold the power button.

Use a copy of your system for the first starts, not the real one. See [testing](testing.md).

Start with the careful version. When it passes three starts in a row:

```sh
./build.sh dual-fast
B550_DUAL=out/fast/b550-dual-32M.rom tools/b550_flash.py update
```

`update` only writes coreboot's own area. The stock BIOS cannot break by it.

Warm starts hide faults: values of the stock BIOS survive a restart. Test power off and a cold start on their own,
with a hand at the power button.

## Remove

```sh
tools/b550_flash.py uninstall
```

puts back the content of your backup in every block this project uses.

## When it does not start

| What you see | What to do |
|---|---|
| Black screen after `once` | reset button |
| Black screen after `always` | restart up to three times, then the stock BIOS comes |
| Stock BIOS does not start either | power supply off for 10 s, once more. Then the external programmer |
| Stock BIOS hangs right after a power off from coreboot | reset button. Known fault of early versions, see [findings](findings.md) |
