# b550-coreboot

coreboot for the Gigabyte B550 AORUS ELITE V2 (rev 1.0/1.1) with a Ryzen 9 5950X.

It is installed next to the stock BIOS, not over it. The stock BIOS stays the default.
A command in Linux starts coreboot once; the reset button always starts the stock BIOS.
So a bad build costs a reset, not a chip.

## State

Tested on one board with one CPU: 102 starts, and the last 28 all reached Linux.
Linux does everything it does under the stock BIOS, at the same speeds.

| | Stock F20c | coreboot |
|---|---|---|
| M.2 slot of the CPU | Gen4 x4, 3200 MB/s | the same |
| Link to the chipset | Gen3 x4 | the same |
| Graphics card (RTX 3080 Ti) | Gen4 x16, 16 GB BAR | the same |
| RAM | DDR4-3200, XMP | the same |
| Boost, one core / all cores | 5.0 / 4.4 GHz | the same, all cores only with the CPU tuning option |
| Network, USB, SATA, sound, fans, sensors | work | work |
| Restart, power off, cold start | work | work |
| Firmware time until the boot loader | 13.9 s | 12.3 s |

Not done: S3 sleep (s2idle works), TPM, Secure Boot, SATA drives in the CPU's M.2 slot,
saved UEFI settings. The firmware's picture appears on one monitor only, the one the graphics card's driver picks. Not tried: Windows, other CPUs, `always` mode on the real board.
Power off and cold start were each tested only a few times.

Other CPUs start without the power management part, which checks for a 5950X (B2).
They stay at a low clock. See [docs/porting.md](docs/porting.md).

## Before you start

Read [docs/install.md](docs/install.md) to the end first. In short:

- Board rev 1.0 or 1.1 with a 32 MiB chip and BIOS F20c. Rev 1.2 and later have a 16 MiB
  chip: nothing here fits them.
- Have a way back that does not need the PC: an external programmer **with a 1.8 V adapter
  and a WSON8 probe**, or at least Gigabyte's Q-Flash Plus stick.
- Keep the backup of your chip on another computer.
- Do not run stock `flashrom -p internal` on this board, not even to read.

You can break your board. There is no warranty of any kind.

## Quick start

```sh
./setup.sh                      # sources at the tested versions, patches, tools
# put your chip backup and Gigabyte's F20c file in place: docs/build.md
./build.sh bringup              # builds SeaBIOS, needed once
./build.sh dual                 # careful version: slow links, less to go wrong
tests/round.sh a build/round    # emulator and checks

sudo tools/b550_flash.py install --plan     # shows the steps, writes nothing
sudo tools/b550_flash.py install
sudo tools/start_once.sh                    # restart into coreboot, once
```

## Files

| Path | Content |
|---|---|
| `patches/` | the port: changes to coreboot, edk2 and one fix for upstream |
| `hook/` | 706 bytes in the stock BIOS that choose which firmware starts |
| `tools/` | flash and boot tools, chip map, score |
| `emu/` | emulator that runs a whole start of coreboot with this board's register values |
| `tests/` | offline tests |
| `configs/` | coreboot configurations |
| `baseline/` | register values of the running stock system |

| Page | Content |
|---|---|
| [docs/build.md](docs/build.md) | what to fetch and how to build |
| [docs/install.md](docs/install.md) | install, first start, recovery |
| [docs/how-it-works.md](docs/how-it-works.md) | chip layout, boot switch, safety nets |
| [docs/findings.md](docs/findings.md) | what this board needs, and every bug with its cause |
| [docs/porting.md](docs/porting.md) | how to do the same for a similar board |
| [docs/testing.md](docs/testing.md) | emulator, test starts, score |
| [docs/goals.md](docs/goals.md) | what others reached on AMD, what is left here |

## What is not here

No vendor code, no BIOS files, no chip dumps. You take them from your own board and from
Gigabyte. An image you build contains your board's serial numbers and MAC address:
do not share it.

## Thanks

- [Knogle/coreboot](https://github.com/Knogle/coreboot) (Fabian Druschke): the Vermeer port
  for the MSI MS-7C02 this is based on
- [Scada04/coreboot-msi-ms7b86](https://gitlab.com/Scada04/coreboot-msi-ms7b86): CPU power
  management and the SeaBIOS patch
- [MrChromebox/edk2](https://github.com/mrchromebox/edk2): the UEFI payload
- coreboot, flashrom, SeaBIOS, edk2, Unicorn

Much of the code and the reverse engineering was done with Claude Code.

## Licence

GPL-2.0-only, see `LICENSE`. Exceptions follow the project they patch: `patches/edk2-b550.patch`
is BSD-2-Clause-Patent, the flashrom patches are GPL-2.0-or-later, the zlib patch has the zlib licence.
