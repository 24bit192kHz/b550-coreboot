# Findings

Faults that came up on the way to a stable start, with cause and fix. From starts on the board and from a recording of what the vendor BIOS F20c writes.
Addresses are SMN unless noted. File names are those in the fork, `src/` left out; `dual/` is in the board's folder in the branch `board`. Rows marked (1) are about the first version of the port, tag `first-port`:
the present code does not write these registers and starts without them.

## Special about this board

**Start watch.** An ITE IT5702 at SMBus address 0x68 resets the board about 20 s after a restart if the firmware does not answer it. The answer is in
[hardware.md](hardware.md#start-watch). `dual/start_watch.c`

**Fan chip.** With bit 6 of an output's control register clear, that output of the IT8688E works backwards: duty 0xff stops it. The curves of the vendor BIOS stop fans and pump if there is no valid CPU
temperature. A chip without any settings runs everything at a safe speed. So the order is: sensor, valid temperature, curves. `superio/ite/common/env_ctrl.c`

**Voltage controller.** The RAA229004 loses modes, offsets and load lines at power off, and the vendor BIOS writes them at every start. Without them, two starts from power off ended with the reset
reason "CPU thermal limit", one of them at 46 °C. `vrm.c`

**SATA inside the CPU.** Bridges 00:08.2 and 00:08.3 must stay hidden. Nobody sets up the controllers behind them, and the first access freezes the board. `devicetree.cb`

**Chipset firmware.** The B550 needs its firmware loaded at every reset. Its ports without a device must be switched off before PCI is scanned, or bus numbers change between starts.
`drivers/amd/promontory19/`

## Faults

| What happened | Cause | Fix |
|---|---|---|
| Stop while the threads start, #GP when loading microcode | the processor read the microcode from the flash while the log was written to the same chip | copy it to the RAM first, load it on one thread of each core |
| Reset after about 20 s | start watch | answer it |
| UEFI froze in a SATA driver | the SATA controllers of the CPU were visible | hide the bridges |
| Everything behind the chipset stops soon after Linux starts | the chipset's root port kept the requester ID from its early detection, 02:00.0 instead of 00:01.2 | write the ID when the link training is done, `soc/amd/vermeer/pcie.c` |
| (1) Stop while PCI is scanned | ports of the Data Fabric (0x0500xxxx) were written after the link training | the vendor's order: before the first link |
| Linux froze right after "32 processors activated", in about every second start | after a reset, CR0.CD turns off the cache of one thread only. MSR 0xc0011023 bit 49 makes it work for the whole core | set it on every thread |
| Cores stay at a low clock | the SMU has no power table | send it, `soc/amd/vermeer/power.c` |
| Power off hangs | SMU message 0x0b puts later processors to sleep, this one ignores it | let the FCH enter S5 by itself |
| Water pump stands still after a start from power off, CPU at 90 °C | control registers of the fan chip without bit 6 | see fan chip |
| The **vendor BIOS** hangs after a power off from Linux under coreboot | the ACPI tables gave the I2C controllers power resources. Linux switched the controllers off, and the vendor BIOS uses I2C 2 before it switches it on | no power resources, as in the vendor's tables |
| UEFI stuck in the driver of the graphics card, once in 47 starts | not proven. coreboot had run the card's legacy ROM before | do not run it. It has not come back since |
| Chipset link does not come up at Gen3 | the equalization word of the link description was 0, the vendor BIOS has 7 | `eq_caps` in `soc/amd/vermeer/dxio.c` |
| (1) Sync flood (reset reason 0x08000800) while Linux starts | six writes next to the Data Fabric ports were missing. Which of them matters is not known | add them |
| Resizable BAR stays at 256 MB | `pci_store_rebar_size()` wrote the size into the wrong bits | first patch of the series |
| One corrected PCIe error in the log, 333 s after each start | machine check bank 22 (NBIO) with its reset mask. Linux reads the banks every five minutes | mask 6 as in the vendor BIOS, `soc/amd/vermeer/mca.c` |

## Starts from power off take longer

CPU reset to the start of the kernel took 1.8 to 1.9 s after a restart and 2.2 to 3.8 s in five starts from power off. Two waits for the fan chip explain the whole
difference: up to 0.4 s until it has the first CPU temperature, and up to 1.6 s until it has measured the speed of the pump. Both are there for safety.

