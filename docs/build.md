# Build

Tested on Arch-based Linux, x86-64. `tests/hook_test.sh` and `tests/board_linux.sh` need KVM and an AMD CPU.

## 1. Tools

git, gcc (with 32-bit support), make, meson, ninja, python 3, nasm, iasl, patch, curl, pciutils and libpci headers,
qemu for `tests/seabios_qemu.sh`. coreboot builds its own cross compiler.

## 2. Sources

```sh
./setup.sh
```

It fetches these versions, applies the patches and builds what is needed. Everything stays in this folder.

| Source | Version | Patch |
|---|---|---|
| github.com/Knogle/coreboot | 2e991a0923cf | `coreboot-1-board.patch`, then `coreboot-2-dual.patch` |
| github.com/mrchromebox/edk2 | 6c14abf865e0 | `edk2-b550.patch` |
| flashrom | v1.8.0 | `tools/flashrom-1.8.0-*.patch`, four builds |
| zlib | 1.3.1 | `tools/zlib-1.3.1-gigabyte.patch`, applied by `build.sh` |

The zlib patch is not a fix. Gigabyte's packer ends some blocks early; with the patch zlib packs the
stock image to the same bytes as Gigabyte did, which proves that the packer is understood.

## 3. Your own files

These are not in the repository.

| File | Where from |
|---|---|
| `official/B550AORUSELITEV2.F20c` | BIOS F20c from Gigabyte's support page for rev 1.0. sha256 `c86d278a4c4527a6e51d346f240a18802c053cbc9fe1a7ca859cb6f2e47b2293` |
| `dumps/factory-F20c-live.rom` | your chip, read under F20c with your settings made |

Read the chip twice and compare:

```sh
umask 077
sudo tools/bin/flashrom-readonly -p internal -r read1.rom
sudo tools/bin/flashrom-readonly -p internal -r read2.rom
sudo cmp read1.rom read2.rom && sudo install -o "$USER" -m 600 read1.rom dumps/factory-F20c-live.rom
(cd dumps && sha256sum factory-F20c-live.rom > SHA256SUMS)
(cd official && sha256sum B550AORUSELITEV2.F20c > SHA256SUMS)
./setup.sh            # again: cuts the stock boot image out of the backup
```

The RAM settings (XMP) are in your dump. AMD's code applies them before coreboot starts. Change them in the
stock setup, then read the chip again.

## 4. Images

```sh
./build.sh bringup      # once: builds SeaBIOS
./build.sh dual         # careful   -> out/b550-dual-32M.rom
./build.sh dual-fast    # fast      -> out/fast/b550-dual-32M.rom
```

`build.sh` never touches the flash. `tools/make_dual.py` checks the result: only the switch and one jump
change in the stock image, everything else outside the two areas is your backup byte for byte.

## Options

| Option | Default | Effect |
|---|---|---|
| `CONFIG_B550_FAST` | on in `dual-fast` | the stock BIOS's link speeds and tuning |
| `CONFIG_B550_CPU_TUNING` | off | power limits and Curve Optimizer offsets of the author's CPU. **Edit the numbers in `power.c` first.** Offsets that are stable on one 5950X crash another |
| `CONFIG_CONSOLE_SPI_FLASH` | on | log in the chip |

Settings of the stock setup that are built into the code, because coreboot does not read the setup:
fan curves (`fan.c`), load line of the voltage controller (`vrm.c`), power table (`power.c`). They are the author's.
The pump output (CPU_OPT) runs at full speed. Compare the curves with your cooler before the first cold start.
