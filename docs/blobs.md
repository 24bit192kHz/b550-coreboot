# Closed firmware

The files that Gigabyte's BIOS F20c has for Ryzen 3000 and 5000 desktop processors (upper 16 MiB, `EFS` at 0x1020000, processor ID `BC0B0500`). Read with `tools/amd_blobs.py`, names from
`util/amdfwtool/amdfwtool.h` in the fork. None of them is in git: the build takes them from the file that you download from Gigabyte.

- `./build.sh dual` does not touch them. AMD's firmware stays in the flash as Gigabyte wrote it.
- `./build.sh full`, and the branch `upstream`, pack the files marked "taken" into a complete image. The choice was made by name and by the order of the start. **No start has proven it.**

Many files exist twice. Subprogram 1 (".1" below) is for Ryzen 5000 (SMU firmware 56.78), subprogram 0 for Ryzen 3000 (46.73).

## Taken (about 1.2 MB)

| Type | Name in amdfwtool | KB | Job |
|---|---|---|---|
| 00 | `PSP_PUBKEY` | 1 | AMD's key. The PSP checks everything else with it |
| 01 | `PSP_BOOTLOADER` | 96 | first program of the PSP |
| 02 | `PSP_SECURED_OS` | 65 | its operating system: answers coreboot's mailbox |
| 03 | `PSP_RECOVERY` | 67 | first program if the second directory is broken |
| 08.1, 12.1 | `PSP_SMU_FIRMWARE`, `2` | 130, 1 | power, clocks and voltages |
| 0a | `ABL_PUBKEY` | 2 | key for the RAM setup |
| 0b | `PSP_FUSE_CHAIN` | 0 | one number with switches. Not from the file: the build writes it (`PSP_SOFTFUSE`) |
| 21 | `WRAPPED_IKEK` | 0 | key for encrypted parts |
| 24.1, 45 | `SEC_GASKET`, `TOS_SEC_POLICY` | 10, 3 | access rights inside the CPU |
| 28 | `DRIVER_ENTRIES` | 106 | drivers of the PSP's system |
| 2a.1 | `MP5` | 58 | small controller in each CCD |
| 30.1 | `ABL0` | 500 | sets up the RAM before coreboot starts |
| 42, 43 | `DXIO`, `DXIO_PUBKEY` | 4, 2 | trains the PCIe links, and its key |
| 44 | `USB_PHY` | 9 | signal settings of the CPU's USB ports |
| 4e | `PMU_PUBKEY` | 2 | key for the RAM training code |
| 50, 51 | `KEYDB_BL`, `KEYDB_TOS` | 4, 1 | further keys |
| 60, 68 | `BIOS_APCB`, `APCB_BK` | 4, 16 | settings of the RAM slots of this board: data, no program |
| 64, 65 | `BIOS_PMUI`, `PMUD` | 40 | RAM training code and data |
| 66 | `BIOS_UCODE` | 23 | microcode. The build puts it into CBFS, not into AMD's directory |
| | chipset firmware, `EFS` + 0x38 | 113 | the B550 cannot store it, so it is loaded at every start |

## Left out

| Type | Name | KB | Why |
|---|---|---|---|
| all ".0" with a ".1" above | SMU, MP5, `ABL0`, training code, settings | 800 | Ryzen 3000 |
| 09, 13, 22 | `SECURED_DEBUG`, `DEBUG_UNLOCK`, `TOKEN_UNLOCK` | 15 | for AMD's own debugging |
| 0c | `PSP_TRUSTLETS` | 128 | firmware TPM |
| 04, 54 | `PSP_NVRAM`, `RPMC_NVRAM` | 384 | storage of that TPM |
| 2d | `S0I3_DRIVER` | 12 | sleep state of laptops |
| 63 | `BIOS_APOB_NV` | 160 | space for saved RAM training. Without it, every start trains the RAM again |
| processor IDs `BC0C0000`, `BC0C0140` | | 4750 | Ryzen 4000G and 5000G |
| lower 16 MiB | | 4330 | first Ryzen generations. `./build.sh full` leaves them as they are |

The vendor's own BIOS (type 62) is replaced by coreboot.

## Differences between a complete image and Gigabyte's

Each file that is taken has the same type, subprogram, instance, flags and content as in Gigabyte's directories. What is different, and harmless as far as the sources say:

- the address mode in each entry is 1 instead of 0. It is ignored when the directory uses mode 1 itself;
- there is an empty slot of 512 bytes for a vendor signature, and no list for other processors in front;
- the RAM settings are padded to 4 KiB, and types 60 and 68.8 are also in the first BIOS directory. Type 00 is also in the second PSP directory;
- the generation marker is 0 instead of FFFFFFFE. Only its lowest bit counts, and that is 0 in both.
