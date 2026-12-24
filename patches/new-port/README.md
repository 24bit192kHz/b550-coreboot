# The new port, as patches

Base: coreboot main at `ccfc2cf86edae51dddda6b062a0d8fd4f0bdeb78`.

1. `git am upstream/*.patch`: the port itself. It starts with the open patches 98211 to 98216 by Aleksandre Todadze and is work in progress; the final series will be split differently.
2. `git am board/*.patch`: only for this board next to the stock BIOS: start switch, hang guard, log in the chip.
3. `build-board.sh` shows the options used.
