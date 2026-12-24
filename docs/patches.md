# The patches

The branch [`upstream`](https://github.com/24bit192kHz/coreboot/commits/upstream) of the fork: coreboot at `ccfc2cf86eda`, then six open changes from coreboot's review, then these 46.
Each has 300 lines at most, builds, and passes coreboot's lint. The message of each commit says why it is needed and how it was tested.

Patches 1 to 3 fix faults that other boards have too.

| | Patch | Original author | Why, or what is special |
|---|---|---|---|
| 1 | device/pci_device: Write the resizable BAR size to its own field |  | The size went into read-only bits, so a card with 16 GB showed 256 MB. Not specific to AMD |
| 2 | soc/amd/common/block/pci: Fix the interrupt swizzle table |  | Two rows of the table for INTx behind bridges were exchanged |
| 3 | soc/amd/common/block/cpu/smm: Wait for the APMC issuer to enter SMM |  | The handler looks for the thread that issued the command. If that thread was late, the command was lost |
| 4 | soc/amd/common/block/cpu: Add SOC_AMD_COMMON_BLOCK_CUSTOM_AP_START | Arthur Heymans | Lets a processor bring its own way to start the threads |
| 5 | soc/amd/picasso: Add more AOAC devices |  | Three power switches that Vermeer's I/O die shares |
| 6 | soc/amd/vermeer: Add the stages before ramstage |  | End of the RAM from the PSP, UART, I2C and SPI |
| 7 | soc/amd/vermeer: Set up the FCH and the PCI windows in ramstage |  | Decoding, clocks, MMIO |
| 8 | soc/amd/vermeer: Add SMM support |  | Power off through the FCH: the SMU of this processor does not do it |
| 9 | soc/amd/vermeer: Start the APs |  | The SMU releases each thread. They ignore INIT and SIPI before |
| 10 | soc/amd/vermeer: Configure the cores |  | Core MSRs, with the public names from illumos and openSIL |
| 11 | soc/amd/vermeer: Set up the machine check banks |  | Masks a corrected PCIe error that every start leaves |
| 12 | soc/amd/vermeer: Set up the I/O die |  | Top of memory, interrupt routing, hidden devices, IOMMU |
| 13 | soc/amd/vermeer: Add ACPI tables |  | From the common AMD code. No power resources for I2C: the vendor BIOS hangs if Linux switched them off |
| 14 | soc/amd/vermeer: Route the interrupts of the FCH |  | Names and registers of the interrupt lines |
| 15 | mb/gigabyte: Add B550 AORUS ELITE V2 |  | The board: flash, GPIOs, interrupts |
| 16 | soc/amd/vermeer: Set up the PCIe ports |  | Speed, equalization, error reporting, ASPM |
| 17 | soc/amd/vermeer: Describe the interface of the DXIO firmware |  | Structures only |
| 18 | soc/amd/vermeer: Train the PCIe links |  | Lanes, resets and the events of the training firmware |
| 19 | soc/amd/vermeer: Train the link to the chipset |  | First and at Gen1. Gen3 once the chipset has its firmware |
| 20 | soc/amd/vermeer: Start the power management of the SMU |  | Power table and features. Without it the cores stay at their reset clock |
| 21 | acpi: Add the generic PCC subspace structure |  | For CPPC |
| 22 | soc/amd/common/block/acpi: Let an SoC generate its CPPC entries |  | For CPPC |
| 23 | soc/amd/vermeer: Offer CPPC |  | Through shared memory. This processor has no CPPC MSRs |
| 24 | soc/amd/vermeer: Describe the memory modules in SMBIOS |  | From the SPD copy in the PSP's report |
| 25 | soc/amd/vermeer: Start the USB controller of the CPU |  | It stays in reset until the SMU starts it |
| 26 | soc/amd/common/block/psp_efs: Add API to load Promontory FW from EFS | Michał Żygowski | Finds the firmware of the chipset in the flash |
| 27 | drivers/amd/promontory19: Load the firmware of the B550 chipset |  | The chipset cannot store it. USB is dead without it |
| 28 | drivers/amd/promontory19: Hide PCIe ports without a device |  | Keeps bus numbers the same after a restart and after power on |
| 29 | Documentation/drivers: Describe the B550 chipset |  |  |
| 30 | superio/ite/common: Support separate fan curves |  | Three points for each fan |
| 31 | superio/ite/common: Read the temperature of AMD CPUs |  | Over TSI. Full speed if there is no temperature |
| 32 | superio/ite: Add IT8688E |  |  |
| 33 | mb/gigabyte/b550_aorus_elite_v2: Control the fans |  |  |
| 34 | mb/gigabyte/b550_aorus_elite_v2: Set up the voltage controller |  | It forgets its settings at power off |
| 35 | mb/gigabyte/b550_aorus_elite_v2: Enable the onboard audio |  |  |
| 36 | util/amdfwtool: Add PLATFORM_VERMEER | Michał Kopeć |  |
| 37 | util/amdfwtool: Add DXIO pubkey and PMU pubkey firmware types | Michał Kopeć |  |
| 38 | util/amdfwtool: Support subprogram 1 of ABL0 | Michał Kopeć |  |
| 39 | util/amdfwtool: Add --sub option to select BIOS firmware subprogram | Michał Kopeć |  |
| 40 | util/amdfwtool: Route Vermeer BIOS directory via EFS bios2_entry | Michał Kopeć |  |
| 41 | util/amdfwtool: Add support for Promontory FW integration | Michał Żygowski |  |
| 42 | util/amdfwtool: Add Promontory19 chipset firmware support | Michał Kopeć |  |
| 43 | util/amdfwread: Add an option to extract the firmware files |  | Takes AMD's parts out of a BIOS file |
| 44 | soc/amd/vermeer: Build the PSP firmware from the vendor BIOS |  | **Built and compared, never started** |
| 45 | Documentation/soc/amd: Describe Vermeer |  |  |
| 46 | Documentation/mainboard: Describe the Gigabyte B550 AORUS ELITE V2 |  |  |

The six open changes below them, 98211 to 98216, are by Aleksandre Todadze, uploaded by Fabian Druschke: layout of the Data Fabric, IOHC, memory holes, PCI windows.

The branch `board` adds five patches that are not meant for coreboot: the start next to the vendor BIOS with its safety nets, see [how-it-works.md](how-it-works.md).
