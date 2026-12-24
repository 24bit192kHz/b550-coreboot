# The closed firmware parts this board needs

Source: the active AMD directory of Gigabyte's BIOS F20c (upper 16 MiB, `EFS` at 0x1020000, processor ID `BC0B0500` = Ryzen 3000 and 5000 desktop). Made with `tools/amd_blobs.py` (2026-12-24). Names from coreboot's
`util/amdfwtool/amdfwtool.h` (patches 92321 to 92328 open). Nothing here is in git; the build has to take the files from Gigabyte's official BIOS file.

**Which half is for the 5950X:** many parts exist twice. Subprogram 1 has SMU version 56.78 (`00.38.4e.00`) = Ryzen 5000. Subprogram 0 has SMU 46.73 = Ryzen 3000. So everything marked "sub 0" can go.

**How the build takes them (2026-12-24):** the branch `upstream` builds a complete 16 MiB image. The user gives the path of Gigabyte's file (`VERMEER_VENDOR_BIOS`), `amdfwread --extract`
saves the parts, `amdfwtool` packs the ones in `src/soc/amd/vermeer/fw.cfg`. Compared with Gigabyte's directories for this CPU: every part we take has the same type, subprogram, instance, flags and content.
Differences left, each harmless as far as the documents say: the address mode in each entry (1 instead of 0; ignored when the directory itself uses mode 1), an empty 512-byte slot for a vendor signature,
no list for other CPUs in front, RAM settings padded to 4 KiB, generation marker 0 instead of FFFFFFFE (only its lowest bit counts, 0 in both). **Only built, never started.**
Also different: there is no entry 63 (space for saved RAM training), so the image cannot keep the training results; AMD's key (00) is also in the second PSP directory, and the RAM settings
(60 and 68.8) also in the first BIOS directory; and AMD's directory has no microcode entries (66), because coreboot brings the microcode in CBFS.

**Status: chosen by name and by the order of the start, not yet proven by a start.** A set with fewer parts is only built and checked offline. It never goes into the chip without the owner's yes.

## Needed (about 1.1 MB)

| Type | Name in amdfwtool | KB | Job |
|---|---|---|---|
| 00 | `PSP_PUBKEY` | 1 | AMD's key; the security processor checks everything else with it |
| 01 | `PSP_BOOTLOADER` | 96 | First program of the security processor |
| 02 | `PSP_SECURED_OS` | 65 | Its operating system: answers coreboot's mailbox, starts the other cores |
| 08.1, 12.1 | `PSP_SMU_FIRMWARE`, `2` | 130, 1 | Power, clocks, voltages, fans of the CPU |
| 0a | `ABL_PUBKEY` | 2 | Key for the RAM setup program |
| 0b | `PSP_FUSE_CHAIN` | 0 | One number with switches, no program |
| 21 | `WRAPPED_IKEK` | 0 | Key for encrypted parts |
| 24.1, 45 | `SEC_GASKET`, `TOS_SEC_POLICY` | 10, 3 | Who may access what inside the CPU |
| 28 | `DRIVER_ENTRIES` | 106 | Drivers of the security processor's system |
| 2a.1 | `MP5` | 58 | Small controller in each CPU chiplet |
| 30.1 | `ABL0` | 500 | Sets up the RAM before coreboot starts (AGESA boot loader) |
| 42, 43 | `DXIO`, `DXIO_PUBKEY` | 4, 2 | Trains the PCIe links, and its key |
| 44 | `USB_PHY` | 9 | Signal settings of the CPU's USB ports |
| 4e | `PMU_PUBKEY` | 2 | Key for the RAM training code |
| 50, 51 | `KEYDB_BL`, `KEYDB_TOS` | 4, 1 | Further keys |
| 60, 68 | `BIOS_APCB`, `APCB_BK` | 4, 16 | Settings of this board's RAM slots (data, no program). Owner's rule: never changed |
| 64, 65 | `BIOS_PMUI`, `PMUD` (1 and 4) | 40 | RAM training code and data |

Outside AMD's directory: the chipset firmware (`EFS` + 38, about 113 KB). The chipset cannot store it, so it is loaded at every start. USB, SATA and network hang on it.

## Not needed

| Type | Name | KB | Why |
|---|---|---|---|
| all "sub 0" | SMU, MP5, policy, `ABL0`, training code, settings | 800 | For Ryzen 3000 |
| 03 | `PSP_RECOVERY` | 67 | Only if the second directory is broken. Worth keeping: it is a safety net |
| 09, 13, 22 | `SECURED_DEBUG`, `DEBUG_UNLOCK`, `TOKEN_UNLOCK` | 15 | For AMD's own debugging |
| 0c | `PSP_TRUSTLETS` | 128 | Firmware TPM. The TPM is not on the owner's list |
| 04, 54 | `PSP_NVRAM`, `RPMC_NVRAM` | 384 | Storage of that TPM |
| 2d | `S0I3_DRIVER` | 12 | Laptop sleep state, this CPU has none |
| 66 | `BIOS_UCODE` | 23 | coreboot brings the microcode itself |
| 63 | `BIOS_APOB_NV` | 160 | Not a blob: space for saved RAM training results. Without it every start trains the RAM anew |
| Two other processor IDs | `BC0C0000`, `BC0C0140` | 4750 | Ryzen 4000G and 5000G |
| Lower 16 MiB | 3 more IDs | 4330 | First Ryzen generations |

The vendor's own BIOS (type 62) is replaced by coreboot.
