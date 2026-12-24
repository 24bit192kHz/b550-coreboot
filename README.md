# b550-coreboot

coreboot for the Gigabyte B550 AORUS ELITE V2 (rev 1.0/1.1) with a Ryzen 9 5950X.

It is installed next to the stock BIOS, not over it. The stock BIOS stays the default.
A command in Linux starts coreboot once; the reset button always starts the stock BIOS.
So a bad build costs a reset, not a chip.

## Overview (2026-12-24)

| | Stock F20c | coreboot |
|---|---|---|
| Reset to the Linux kernel | 8.3 s | **1.8 s** |
| Reset to the desktop | 13.4 s | **7.0 s** |
| Drives, network, USB, sound, RAM 3200, boost, fans, sensors | work | the same |
| PCIe speeds, 16 GB BAR of the graphics card | full | the same |
| Restart | works | works |
| Cold start | works | works |
| Power off | works | worked with the first port, not tried yet with the new one |

**Done:** a new, small port in the style of coreboot's own AMD boards ([patches/new-port](patches/new-port), no replayed vendor tables), split into 46 patches of at most 300 lines, each [explained in plain words](docs/patches.md).
It passes all 52 checks of `tools/score.py` against the stock BIOS. It replaces the first port (25,200 lines), which `build.sh` still builds.

The AMD firmware can be taken from Gigabyte's official file at build time ([docs/blobs.md](docs/blobs.md)). That image is only compared offline, it has never been started.

**Next:** review of the patches by the owner, own kernel, 10 passes in a row.

**Later:** settings from Linux, tuning.

**Not possible or not worth it:** S3 sleep, much less than 1.8 s to the kernel, a firmware picture without the graphics card's own driver.

Not done: TPM, Secure Boot. Not tried: Windows, other CPUs.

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
