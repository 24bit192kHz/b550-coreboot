# Testing

## Offline

Needs `./setup.sh`, your backup and Gigabyte's file ([this-board.md](this-board.md), step 3) and `./build.sh dual`.

```sh
sudo tools/save_baseline.sh     # once, under the vendor BIOS: register values of your PC for the emulator
tests/prepare.sh                # once
tests/round.sh a build/round    # emulator with injected faults, switch, checks. About 3 minutes
tests/round.sh b build/round    # flash, boot and log tools against an emulated chip. About 2 minutes
tests/round.sh c build/round    # coreboot, GRUB or UEFI, and Linux on 32 threads. Heavy: run it on its own
```

Test the image that you are going to write, not one that is nearly the same.

| Test | Shows |
|---|---|
| `emu/faults.sh` | 22 whole starts: from power off, fan chip empty, dead SMU, missing links, broken flash and others. Writes to the flash only in the log area, RAM voltage never written |
| `tests/hook_test.sh` | the switch on a real CPU through KVM: the state for the vendor BIOS is restored bit for bit, bad CMOS bytes and damaged images lead to the vendor BIOS |
| `tests/flash_tool_test.py` | install, update and uninstall with power cuts at every step. After each cut, a model of the PSP checks what would still start |
| `tests/dual_fence_test.c` | every opcode and block against the write filter of flashrom |
| `tests/board_tables_test.py` | the PCIe links in the code are those in the vendor BIOS |
| `tests/board_linux.sh` | memory map, ACPI, SMBIOS and SMM with a real Linux kernel. Expects the RAM, drives and graphics card of the author's PC, see the `want` lines |

KVM and an AMD processor are needed for `hook_test.sh` and `board_linux.sh`.

`save_baseline.sh` writes files with serial numbers into `baseline/`. git ignores them. The register values that are in the repository, `smn-live.txt`, `gpio.txt` and `fch-live.txt`, are from the
author's board, so the emulator fits this board only.

## On the board

Use a second installation or a snapshot: no data drives in `fstab`, no timers that write to `/boot`, and a service that saves `dmesg` early. Let systemd use the watchdog there
(`RuntimeWatchdogSec=60`, module `sp5100_tco`).

After each start, check in this order: fans and pump, temperatures, kernel log, then everything else.

## Comparison with the vendor BIOS

```sh
sudo tools/score.py run stock.json          # once, under the vendor BIOS
sudo tools/score.py run now.json            # under coreboot
sudo tools/score.py compare stock.json now.json --fast
```

It needs `perf`, `ethtool`, `dmidecode`, `aplay` (alsa-utils) and, for an NVIDIA card, `nvidia-smi`. One line per item, PASS or FAIL: every drive with its speed, network, every USB controller, graphics driver, monitors, sound, threads, boost clock, RAM, temperatures, fans, PCIe links, Resizable
BAR, new kernel errors, machine check registers, failed services.

The network lines need a second computer, and restart and power off cannot be measured from inside. Without these options, their lines FAIL:

```sh
tools/score.py serve 5000                                       # on the second computer
sudo tools/score.py run now.json --net OTHER-COMPUTER:5000      # and the same for stock.json
sudo tools/score.py compare stock.json now.json --fast --note restart=ok --note poweroff=ok     # after you tried both
```

Some lines check the system of the author's PC and FAIL on others: GRUB with btrfs and without snapshots, the desktop Hyprland, an RTX card, a pump above 2000 rpm at CPU_OPT.

On the author's PC, all lines passed in ten starts in a row, two of them from power off.
