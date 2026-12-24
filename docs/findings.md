# What this board needs

Found by running the stock BIOS F20c in an emulator, recording every register write, and by 102 starts on the board.
Addresses are SMN unless noted. Module names are those in the stock image.

## Things outside the coreboot tree's usual scope

**Start watch.** An ITE IT5702 (USB, RGB, Q-Flash Plus) sits at SMBus address 0x68, 100 kHz. The stock reset code tells
it to expect a start. If nobody answers, it pulls the reset line after about 20 s, whatever the firmware is doing. The answer: read
16 bytes at 0x10, compare the signature 5ac3a53c, write 0x0e=1, 0x0d=0x78, 0x0f=0x90. Read the block through the I/O ports: through the
MMIO window the first byte got lost. `start_watch.c`

**Fan chip.** IT8688E at 0x2e, monitor at 0xa40. Output 5 (CPU_OPT) is often a pump. With bit 6 of the control register clear,
an output works backwards: duty 0xff stops it. The stock curves without a valid CPU temperature stop pump and fans. An empty chip runs
everything at a safe speed. So: empty chip first, then the sensor, then a valid temperature, then the curves. `fan.c`

**Voltage controller.** A RAA229004 on SMBus. The stock BIOS sets modes, offsets and load lines at every start; a power off loses them.
Without them two cold starts ended with the reset reason "CPU thermal limit", one of them at 46 °C. `vrm.c`

**SATA inside the CPU.** The stock BIOS hides bridges 00:08.2 and 00:08.3. Nobody sets up the controllers behind them,
and the first access freezes the board. `io.c`

**Chipset firmware.** The B550 chipset (Promontory) needs its USB firmware uploaded, and a second setup of ports and
signal levels. Ports without a device must be switched off before PCI is scanned, or the bus numbers move. `promontory.c`

**GPIO names.** PERST# is GPIO136 for the x16 slot, GPIO3 for M2A_CPU, GPIO140 for the chipset. The slot type pin of M2A_CPU is GPIO116.

| Link | Lanes | Root port |
|---|---|---|
| x16 slot | 16-31 | 00:03.1 |
| M2A_CPU | 0-7 | 00:01.1 |
| B550 | 8-11 | 00:01.2 |

## Bugs, causes, fixes

| What happened | Cause | Fix |
|---|---|---|
| Stop in the CPU thread start, #GP while loading microcode | the CPU read the microcode from the flash chip while the log was written to the same chip | copy it to RAM, first thread of each core only |
| Reset after about 20 s | start watch, see above | answer it |
| UEFI froze on a SATA driver | the hidden SATA controllers | hide them again |
| Everything behind the chipset stops soon after Linux starts | the chipset's root port kept the PCI ID of its early detection (02:00.0 instead of 00:01.2) | write the port ID, 11440084 |
| Stop while scanning PCI | data fabric ports (0x0500xxxx) written after the link training | the stock order: before the first link |
| Linux freezes right after "32 processors activated", about every second start | MSR C0011023 bit 49 (CombineCr0Cd) was 0 | set it on every thread |
| All cores at 3.7 instead of 4.3 GHz | power limits and offsets of the stock setup are not in the RAM of the power controller | send them, optional |
| Power off hangs | SMU message 0x0b is for Cezanne; the 5950X never does it | switch off through the PM registers as F20c does |
| Water pump stands still after a cold start, CPU at 90 °C | control registers without bit 6 | see fan chip |
| Stock BIOS hangs after a power off from coreboot | our ACPI tables gave the I2C controllers power resources, Linux switched them off, and the stock BIOS uses I2C2 before it switches it on | no power resources, as in F20c |
| UEFI stuck in the graphics card's driver, once in 47 starts | not proven. coreboot had run the card's legacy ROM before | do not run it. 48 good starts since |
| Chipset link does not come up at Gen3 | word `misc` of the link description was 0, the stock BIOS has 7 | 7. All other fields were equal |
| Sync flood (reset reason 0x08000800) while Linux starts | six writes next to the fabric ports were missing: 05000000 = 0 before, 14714884, 14714c88, 1471508c, 14715490, 14714480 = 0x40 after | add them. Which of the six matters is not known |
| Resizable BAR stays at 256 MB | `pci_store_rebar_size()` wrote the size into the wrong bits | `patches/upstream-rebar-size.patch` |

## Start from power off

`before_linux` of `tools/score.py` (CPU reset to the start of the kernel) is 1.8 to 1.9 s after a restart, and 2.2, 2.2, 3.2, 3.2 and 3.8 s in five
starts from power off. The console log accounts for the whole difference, to within 0.02 s. Two waits for the fan chip cause it:

| Wait | After a restart | From power off |
|---|---|---|
| fan controller setup (`PNP: 002e.4 init`). By the source: until the chip has the first CPU temperature | 2 ms | 376 to 400 ms |
| water pump check before the payload starts (`BS_POST_DEVICE`) | 0 ms | 2, 12, 1004, 1005, 1616 ms |

Both are there for safety and stay. Why the first pump speed takes about one second is not known: the chip's measuring period has not been read.
Starting both measurements in the bootblock might hide the waits. That is not tried. A start that logs the raw counter comes first.

## Not coreboot's fault

A SATA SSD (Kingston SA400) drops from 415 to 126 MB/s now and then, and a KVM switch's virtual USB drive sometimes
costs 30 s at the start. Both happen under the stock BIOS too. Count such events in the journal of the stock starts before
looking for a bug.

## A PCIe error that shows up only after five minutes

Linux reads the machine check banks every five minutes. With the reset values it then reports one corrected error of the NBIO
(`MC22_STATUS 0x982040000001010b`, PCIE_Sideband), 333 seconds after every start. The vendor BIOS masks it: `MCA_CTL_MASK` of
bank 22 is 6. A test that looks at the kernel log after a minute does not see it, so `tools/score.py` also reads the status
registers. Of 182 documented CPU registers, the machine check banks were the only ones that still differed from the vendor BIOS.

## Sources of the values

`baseline/smn-live.txt`, `gpio.txt`, `fch-live.txt` are from the running stock system. `docs/chip-map.txt` accounts for
every byte of the 32 MiB. `docs/cpm-tables.txt` has the board tables of the stock BIOS: lanes, resets, clocks.
