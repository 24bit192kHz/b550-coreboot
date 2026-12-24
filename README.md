# b550-coreboot

Guides, build script, flash tools, emulator and tests for running [coreboot](https://www.coreboot.org) on the
**Gigabyte B550 AORUS ELITE V2** (rev 1.0) with a **Ryzen 9 5950X**, and for bringing it to similar AM4 boards.

The coreboot code itself is in the fork [24bit192kHz/coreboot](https://github.com/24bit192kHz/coreboot).

## Start here

| You have | Read |
|---|---|
| this exact board | **[docs/this-board.md](docs/this-board.md)**: build, install, first start, daily use, recovery |
| another AM4 board with a Ryzen 5000 | **[docs/similar-board.md](docs/similar-board.md)**: what you can reuse, what to change, where to get each value |

## How it is installed

The vendor BIOS stays in the flash and stays the default. A small switch in it can start coreboot from a free area instead, for one start at a time.
After a start that fails, the reset button leads back to the vendor BIOS.

You can still break your board: installing the switch rewrites the image that the processor boots. **Have an external programmer
with a 1.8 V adapter and a WSON-8 probe.** There is no warranty of any kind.

## Status

| | |
|---|---|
| Tested | Ryzen 9 5950X, four 16 GiB DDR4-3200 modules, RTX 3080 Ti, Linux. All cores with boost, PCIe Gen4, chipset at Gen3, Resizable BAR, NVMe, SATA, USB, network, sound, fan control, restart, power off, start from power off |
| Payloads | GRUB (no picture before Linux has its graphics driver), UEFI from edk2 (picture and menu) |
| Not tested | board rev 1.1, other Ryzen 5000 desktop processors, Windows, PS/2, TPM header |
| Built, never started | a complete image without the vendor BIOS (`./build.sh full`) |
| Not supported | S3 sleep, Secure Boot, Ryzen 3000, processors with graphics, board rev 1.2 and later (16 MiB flash) |

RAM training is done by AMD's firmware on the security processor, as on every Ryzen board. coreboot cannot replace that part.
[docs/blobs.md](docs/blobs.md) lists each closed file.

## Reference

| Page | Content |
|---|---|
| [hardware.md](docs/hardware.md) | chips, lanes, GPIOs, buses, flash layout |
| [how-it-works.md](docs/how-it-works.md) | boot switch, boot modes, safety nets, CMOS bytes |
| [findings.md](docs/findings.md) | every fault that came up, with cause and fix |
| [debugging.md](docs/debugging.md) | finding a fault without a serial port |
| [testing.md](docs/testing.md) | emulator, tests, comparison with the vendor BIOS |
| [blobs.md](docs/blobs.md) | the closed firmware parts |
| [patches.md](docs/patches.md) | the 46 patches of the port, one line each |
| [related-work.md](docs/related-work.md) | other AMD desktop ports, open problems, sources |

The processor, the chipset, the fan chip and the board are documented in the fork, in coreboot's own
[Documentation](https://github.com/24bit192kHz/coreboot/tree/board/Documentation) folder: `soc/amd/vermeer.md`, `drivers/promontory19.md`,
`superio/ite/it8688e.md`, `mainboard/gigabyte/b550_aorus_elite_v2.md`.

## Folders

| Folder | Content |
|---|---|
| `tools/` | flash and boot tools, readers for BIOS files, comparison with the vendor BIOS |
| `hook/` | the switch in the vendor BIOS |
| `emu/` | emulator that runs a whole start of coreboot with register values of this board |
| `tests/` | offline tests |
| `configs/`, `patches/` | coreboot options, patches for GRUB and edk2 |
| `baseline/` | register values of the running vendor BIOS, for the emulator |

There is no vendor code, BIOS file or flash dump here. You take them from your own board and from Gigabyte's website.
**Do not share an image you built with `./build.sh dual`:** it contains the serial numbers of your board.

The first version of this port, before the code was rewritten for coreboot, is under the tag `first-port`.

## Credits

- Aleksandre Todadze: coreboot for Vermeer (changes 98211 to 98216) and [coreboot-msi-ms7b86](https://gitlab.com/Scada04/coreboot-msi-ms7b86).
  Fabian Druschke: [Knogle/coreboot](https://github.com/Knogle/coreboot). The first version of this port started from that tree.
- Michał Kopeć and Michał Żygowski (3mdeb): `amdfwtool` for Vermeer and Promontory. Arthur Heymans: `CUSTOM_AP_START`.
- GRUB drivers: Patrick Rudolph and Sven Anderson (xHCI), Mate Kukri (NVMe), collected by Leah Rowe for [Libreboot](https://libreboot.org).
- [MrChromebox/edk2](https://github.com/mrchromebox/edk2), coreboot, flashrom, Unicorn, illumos, openSIL.

Much of the code and of the reverse engineering was done with Claude Code.

## Licence

GPL-2.0-only, see `LICENSE`. Patches follow the project they change: `grub-b550.patch` GPL-3.0-or-later, `edk2-b550.patch`
BSD-2-Clause-Patent, the flashrom patches GPL-2.0-or-later, the zlib patch the zlib licence.
