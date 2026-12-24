# Related work

State of December 2026. Descriptions of other ports are their authors' own.

## AMD desktop boards with coreboot

| Port | Processor | State |
|---|---|---|
| [ASRock X370 Killer SLI/ac](https://hanetzer.github.io/Asrock-X370-Killer-Sli-AC-Coreboot/) (2023, [change 77879](https://review.coreboot.org/c/coreboot/+/77879)) | Picasso with graphics | started Linux with limits, not merged |
| [MSI B450 Gaming Plus](https://gitlab.com/Scada04/coreboot-msi-ms7b86) (Aleksandre Todadze, active) | 5950X | drives, USB, network, graphics at Gen3, fan curves, RAM menu, TPM as an experiment |
| [MSI B450 Tomahawk Max II, ASRock Rack B565D4](https://github.com/Knogle/coreboot) (Fabian Druschke, active) | 5950X, 5600X and others | share that code. The first version of the port here started from this tree |
| [MSI PRO B850-P](https://docs.dasharo.com/variants/msi_b850/releases/) (3mdeb) | AM5, 8000G | Dasharo, on AMD's openSIL |
| This port | 5950X on B550 | see the [front page](../README.md) |

Changes for Vermeer in coreboot's review: [98211 to 98216](https://review.coreboot.org/c/coreboot/+/98212) (processor), 92321 to 92328 (`amdfwtool`).

## Open problems

| Problem | State |
|---|---|
| RAM training without AMD's firmware | runs on the PSP, from files signed by AMD, before the first x86 instruction. [openSIL](https://github.com/openSIL/openSIL) does not replace it. A [voltage glitch](https://arxiv.org/abs/2108.04575) can run own code on the PSP of Zen 3, but it needs extra wires and does not work at every start |
| S3 sleep | no port for this processor reports it working |
| TPM | works in the B450 port as an experiment. It stores data in the flash area that the vendor BIOS uses |
| Settings menu | the B450 port has one for RAM. Not here |
| Other processors of the family | untested here |

## Sources for register names

| Source | Covers |
|---|---|
| [illumos](https://github.com/oxidecomputer/illumos-gate/tree/stlouis/usr/src/uts) by Oxide | Milan, the server processor with the same cores: core MSRs, SMU messages, DXIO, PCIe straps |
| [openSIL](https://github.com/openSIL/openSIL), branch `genoa_poc` | IOHC |
| Linux, `drivers/gpu/drm/amd/include/asic_reg` | PCIe core registers |
| AMD documents 56214 and 55898 (public) | registers of family 19h, machine check banks |
| coreboot, `src/soc/amd` | FCH, SMBus, eSPI, GPIO of the same generation |
