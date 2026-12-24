# Hardware

Gigabyte B550 AORUS ELITE V2, rev 1.0. Found by reading the running board, by recording the register writes of the vendor BIOS F20c in an emulator, and by starts on
the board.

## Chips

| Part | Chip | Where |
|---|---|---|
| Flash | Macronix MX25U25643G, 32 MiB, 1.8 V, WSON-8 | between the M2A_CPU slot and the rear connectors, next to SYS_FAN2 |
| Chipset | AMD B550 (Promontory19) | CPU root port 00:01.2 |
| Super I/O, fans | ITE IT8688E | LPC 0x2e, monitor at I/O 0xa40 |
| CPU and SoC voltage | Renesas RAA229004 | I2C bus 2, address 0x60 |
| RAM voltage | Nuvoton NCT3933 | SMBus, address 0x15 |
| USB, RGB, Q-Flash Plus, start watch | ITE IT5702 | SMBus, address 0x68 |
| Network | Realtek RTL8125 | behind the chipset |
| Sound | Realtek ALCS1200A. The vendor BIOS calls it ALC1220 | HD audio of the CPU |

I2C bus 2 and SMBus 0 share GPIO 113 and 114.

## PCIe links of the CPU

| Link | Lanes | Root port | Reset (PERST#) |
|---|---|---|---|
| PCIEX16 | 16-31 | 00:03.1 | GPIO 136 |
| M2A_CPU | 0-7, four in use | 00:01.1 | GPIO 3 |
| B550 | 8-11 | 00:01.2 | GPIO 140 |

GPIO 26 is a common reset for all of them.

The board has no SATA ports of the CPU. The vendor BIOS hides bridges 00:08.2 and 00:08.3 with the SATA controllers behind them, and nobody sets these up: the first access freezes the
board.

## Fan headers

| Header | Output of the IT8688E |
|---|---|
| CPU_FAN | 1 |
| SYS_FAN1 | 2 |
| SYS_FAN2 | 3 |
| SYS_FAN3 | 4 |
| CPU_OPT | 5 |

GPIO 5, 21, 135, 138 and 141 select the type of control, one pin for each header: PWM while the pin floats, voltage while it is low. Which pin belongs to which header is not known.

## Start watch

The IT5702 expects a sign of life after a restart that the vendor BIOS started. Without it, the chip pulls the reset line after about 20 s, whatever the firmware is doing.
The answer, at 100 kHz:

1. Read the block at command 0x10. It starts with the signature `5ac3a53c`.
2. Write 1 to register 0x0e and 0x78 to 0x0d.
3. Write 0x90 to register 0x0f.

Read the block through the I/O ports of the SMBus controller. Through its MMIO window the first byte got lost.
Code: `dual/start_watch.c` in the branch `board`.

## Flash layout

Ryzen 3000 and 5000 processors without graphics use the upper 16 MiB, all others the lower.

| Offset | Content |
|---|---|
| 0x0020000 | Embedded Firmware Structure for the first Ryzen generations |
| 0x0a10000-0x0a90000 | empty in F20c, used for coreboot's log |
| 0x1020000 | Embedded Firmware Structure for this processor |
| 0x1037000-0x10e8000 | settings of the vendor BIOS |
| 0x1279000, 0x16d1000 | BIOS directory for this processor, first and second level |
| 0x1e40000 | board data: IDs, serial number. Only your backup has them |
| 0x1e42000-0x1f0e000 | the vendor's x86 BIOS, compressed (directory entry 0x62) |
| 0x1f10000-0x2000000 | empty in F20c, used for coreboot |

`tools/amd_dirs.py FILE` prints all directories of a BIOS file, `tools/chip_map.py` accounts for every byte of a backup. Its result for F20c is [chip-map.txt](chip-map.txt).

## CMOS

Bank 1 is at ports 0x72 and 0x73. AMD's firmware uses bytes 0x04 to 0x07 and 0x0d for the RAM voltage and the state of the RAM training. **Never write 0x04 to 0x07.** The other bytes that this
project uses are listed in [how-it-works.md](how-it-works.md#cmos-bytes).

## Pins to leave alone

Pin 10 of the IT8688E switches the main voltages. Driving its GPIO low turns the board off.
