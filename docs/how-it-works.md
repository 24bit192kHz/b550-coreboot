# How it works

## Start order

1. The PSP, a small ARM core in the CPU, runs AMD's firmware from the chip and trains the RAM.
2. It unpacks the BIOS image (directory entry 0x62) into RAM and starts the x86 cores there.
3. Normally that is the stock BIOS. Here the reset vector of that image jumps to the switch first.
4. The switch looks at five CMOS bytes. Not armed: it jumps to the stock entry and nothing has changed.
   Armed: it checks coreboot's header and checksum, copies the bootblock to RAM and starts it.

Steps 1 and 2 are the vendor's in both cases. coreboot has no code for RAM training.

## Chip layout

| Range | Content |
|---|---|
| 0x0a10000-0x0a90000 | coreboot's log. Holds about nine starts (57 KB each), then coreboot stops writing |
| 0x1e42000-0x1f0e000 | the stock BIOS image, packed again with the switch in it |
| 0x1f0e000-0x1f10000 | must stay empty: the stock BIOS stops its search for free space here |
| 0x1f10000-0x2000000 | coreboot: header, bootblock, UEFI payload, SeaBIOS |

240 of 8192 blocks change. Everything else stays as it is in your backup.

The PSP of this CPU does not check a signature of the BIOS image unless the CPU was locked to a board
vendor (Platform Secure Boot fuse). This board is not locked. A locked CPU would not even start the
stock BIOS here, because the key entry is missing.

## Boot modes

`tools/b550_boot.py` writes the CMOS bytes.

| Mode | Effect |
|---|---|
| `off` | stock BIOS, the default |
| `check` | the switch tests the image in the chip, then starts the stock BIOS |
| `once` | coreboot once. The mode is cleared before coreboot runs, so any reset is stock again |
| `once seabios` | the same with SeaBIOS as payload |
| `once groups=HEX` | the same with a choice of setting groups, see below |
| `always` | coreboot every time. After three starts without `confirm` it is the stock BIOS again |
| `stock-first` | stock once, then as `always` |

A cleared CMOS also means the stock BIOS.

## Safety nets

- **Reset button.** After `once` it always leads to the stock BIOS.
- **Hang guard.** The chipset's watchdog resets the board 240 s after the start of coreboot unless Linux takes
  it over. Not in mode `always`.
- **Marks in CMOS.** Each stage leaves a mark. `tools/read_crumbs.py` under the stock BIOS tells how far
  the last start got.
- **Log in the chip.** `tools/b550_flash.py log` prints the console of the last starts.
- **Fenced writes.** The flashrom builds used here can only erase and program the ranges of this project.
  `update` cannot touch anything the stock BIOS needs.

## Two versions

`dual` (careful) leaves the PCIe links at Gen1 and sets only what is needed. `dual-fast` does what the stock
BIOS does. The settings of the fast version are split into groups, so a bad one can be found without a new
image: `once groups=c0`, then add one bit at a time.

| Bit | Group |
|---|---|
| 01 | ports of the data fabric |
| 02 | credits and time slots of the I/O die |
| 04 | I/O hub |
| 08 | link straps |
| 10 | chipset link at Gen3 |
| 20 | I/O memory unit |
| 40 | USB signal settings |
| 80 | CPU power management |

## CMOS bytes

Bank 1, ports 0x72/0x73. The stock BIOS leaves e0-ff at zero.

| Byte | Meaning |
|---|---|
| 04-07 | **not ours**: RAM voltage and training marks of AMD's firmware. Never write them |
| e0-e2 | SMI count, last command, source |
| e3-e7 | switch: 0x5c, mode, complement of the mode, tries left, result |
| e8-eb | stages reached, devices found, CPU threads that answered, magic |
| ec, ed | how far the UEFI payload got |
| ee, ef | payload or setting groups for one start |
| f0-ff | first instruction, bootblock, last 12 POST codes |
