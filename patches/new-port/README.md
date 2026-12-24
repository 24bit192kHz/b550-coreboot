# The new port, as patches

Base: coreboot main at `ccfc2cf86edae51dddda6b062a0d8fd4f0bdeb78`. Apply the folders in this order with `git am`:

1. `open/`: six patches that wait in coreboot's review (98211 to 98216), by Aleksandre Todadze, with Fabian Druschke, who uploaded them.
2. `series/`: the port, 45 patches of at most 300 lines. Eight of them are other people's patches to `amdfwtool` and the EFS code, and one to the CPU start code, with their names.
   From the mainboard patch on, each one builds. The ones before it are only style checked, because no board uses the code yet.
3. `board/`: only for running next to the stock BIOS: start switch, hang guard, log in the chip. Not meant for coreboot.

[docs/patches.md](../../docs/patches.md) explains each patch of the series in plain words. `build-board.sh` shows the options used.
