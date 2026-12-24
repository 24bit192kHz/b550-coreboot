# Debugging without a serial port

The board has no serial connector, and a graphics card shows nothing before its own driver runs. These are the ways to see what happens.

## Marks in CMOS

Each stage sets a bit, and the last 12 POST codes are kept. The bytes survive a reset.

```sh
sudo tools/read_crumbs.py
```

prints what was reached, what was not, which devices were found, how many threads answered, and the POST codes. Read them under the vendor BIOS right after the failed start. The next start of
coreboot begins a new record and prints the old one into its log.

With the UEFI as payload, the marks also name the driver that ran last and the PCI device it worked on.

## Log in the flash

The branch `board` writes the console to 512 KiB in the lower half of the flash, line by line, from the bootblock on. It is still there after a reset or a power loss.

```sh
sudo tools/b550_flash.py log
sudo tools/b550_flash.py clear-log
```

With a dead board, `tools/read_log.sh` reads only this area with an external programmer, in seconds instead of minutes.

The log sits in the chip that the microcode comes from. Both at once stopped the board during the start of the threads: copy such data to the RAM first.

After a good start, `cbmem -c` and `cbmem -t` from coreboot's `util/cbmem` show messages and times.

## Emulator

`emu/emu.py` runs the image from the reset vector to the payload. It uses the register values of the running vendor BIOS in `baseline/`, models the parts that coreboot
waits for: SMU, DXIO, fan chip, SMBus, flash, chipset. Registers without a known value read as zero, and `--unknown` changes that.

```sh
tools/venv/bin/python emu/emu.py out/b550-dual-32M.rom --arm 2 --max-seconds 200 --log log.txt
tools/venv/bin/python emu/emu.py -h          # faults to inject, power-on state, traces
```

Good for order, loops, wrong addresses and missing time limits. It cannot show RAM or PCIe training, electrical faults, or whether AMD's firmware accepts a value.

It stops where the vendor BIOS would take over. The recordings of the vendor BIOS that [findings.md](findings.md) mentions were made with a setup that is not in this repository.

## Reset reasons

After an unexpected reset, the FCH keeps the reason in its PM register 0xc0. Linux prints it at the next start:

```sh
journalctl -k | grep -i 'reset reason\|Previous system reset'
```

Two that came up here: `0x08000800` (sync flood: a fatal error in the I/O die) and "CPU thermal limit", which meant wrong settings of the voltage controller and not heat.

## Machine check registers

Linux reads them every five minutes, so an error can appear in the kernel log long after a start that looked good. `tools/score.py` reads them directly.

