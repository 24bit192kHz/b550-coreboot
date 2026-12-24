# How it works

Terms: **PSP**, the security processor in the CPU. **SMU**, its power management processor. **FCH**, the part of the CPU with SPI, SMBus, GPIO and timers. **DXIO**, the firmware that trains the
PCIe links. **SMN**, the register bus inside the CPU. **APCB**, the RAM settings of the board. **CBFS**, coreboot's file system in the flash.

## Start order

1. The PSP runs AMD's firmware from the flash and trains the RAM.
2. It unpacks the x86 BIOS (directory entry 0x62) into the RAM and releases the first core there.
3. Normally that is the vendor BIOS. After the installation, the first instruction of that image jumps to the switch (`hook/hook.S`).
4. The switch reads its mode in CMOS. If no start of coreboot is armed, it jumps to the vendor's entry point, and nothing has changed. If one is armed, it checks the header and the
   checksum of coreboot's bootblock, copies it to the RAM and starts it.

Steps 1 and 2 are AMD's in both cases.

The PSP does not check a signature of the x86 BIOS unless the processor was locked to a board vendor (Platform Secure Boot).

## What changes in the flash

| Range | Content |
|---|---|
| 0x0a10000-0x0a90000 | log of coreboot |
| 0x1e42000-0x1f0e000 | the vendor's x86 BIOS, packed again with the switch in it |
| 0x1f0e000-0x1f10000 | must stay empty: the vendor BIOS ends its search for free space here |
| 0x1f10000-0x2000000 | header, bootblock and CBFS of coreboot with both payloads |

Everything else stays as it is in your backup, including the settings and the RAM profile.

Packing the vendor image again needs its packer. It is zlib with one difference: some blocks end early. With `tools/zlib-1.3.1-gigabyte.patch`, zlib turns Gigabyte's image into the same bytes
as in Gigabyte's file, which shows that the packer is understood.

## Boot modes

`tools/b550_boot.py` writes the CMOS bytes.

| Mode | Effect |
|---|---|
| `off` | vendor BIOS, the default |
| `check` | the switch tests the image in the chip, then starts the vendor BIOS |
| `once` | coreboot once, with GRUB. The mode is cleared before coreboot runs, so any reset leads to the vendor BIOS |
| `once uefi`, `once menu` | the same with the UEFI, or with its menu |
| `always` | coreboot at every start. After three starts without `confirm`, the vendor BIOS. A reset does not lead back at once, and the hang guard is off |
| `stock-first` | the vendor BIOS once, then as `always` |

If the CMOS is cleared, the vendor BIOS starts.

`tools/keep_coreboot.sh on` is the mode for daily use: the last step of each clean shutdown arms `once`. A hang never gets there.

## Safety nets

None of these are in the patches for coreboot. The switch and the flash tools are in this repository, the others in the branch `board` of the fork.

- **Reset button.** Leads to the vendor BIOS, except in the modes `always` and `stock-first`.
- **Hang guard** (`dual/hang_guard.c`). The watchdog of the FCH resets the board 240 s after the start of coreboot, unless Linux takes it over with `sp5100_tco`. That includes the time in the menu of the UEFI. Not in mode `always`.
- **Marks in CMOS** (`dual/crumbs.c`) and **log in the flash** (`dual/flash_log.c`), see [debugging.md](debugging.md).
- **Pump check** (`dual/pump.c`). If the pump at CPU_OPT does not turn, the fan chip goes back to its state after a power loss: pump at full speed, fans at medium speed.
- **Restricted flash tools.** The flashrom builds in `tools/bin` refuse to erase or program anything outside the ranges of this project. `update` cannot reach anything the vendor BIOS
  needs.

## CMOS bytes

Bank 1. The vendor BIOS leaves e0 to ff alone.

| Byte | Meaning |
|---|---|
| 04-07, 0d | **AMD's**: RAM voltage, failed trainings, marks, state of the training |
| e3-e7 | switch: 0x5c, mode, complement of the mode, tries left, result |
| e8, e9 | how far the start got, which devices were found |
| ea, eb | threads that answered, 0xb5 |
| ec, ed | number of lines that did not fit into the log. The UEFI uses them for its marks |
| ee, ef | payload for one start: `U` UEFI, `M` its menu. ef is not used any more |
| f2, f3 | 0xcb, next place in the list |
| f4-ff | the last 12 POST codes |

With the UEFI as payload, f2 changes to 0xcc, and f3 to ff name the last driver and its device.
