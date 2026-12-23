# Testing

## Offline

```sh
tests/round.sh a build/round    # emulator with injected faults, switch, checks. 1 to 3 minutes
tests/round.sh b build/round    # flash, boot and log tools against an emulated chip. 2 minutes
tests/round.sh c build/round    # UEFI, boot loader and Linux on 32 real threads through KVM. Run it alone
```

`IMAGE=careful` or `IMAGE=fast` limits it to one image. Test the image you are going to write, not one that is nearly the same.

| Test | Shows |
|---|---|
| `emu/faults.sh` | 22 whole starts: cold, fan chip empty, dead power controller, missing links, broken flash. Flash writes only in the log area, RAM voltage never written |
| `tests/hook_test.sh` | the switch on a real CPU: stock state restored bit for bit, bad CMOS and damaged images lead to the stock BIOS |
| `tests/flash_tool_test.py` | install, update, uninstall with 89 power cuts. A model of the PSP checks after each one what would still boot |
| `tests/dual_fence_test.c` | every opcode and block against the write filter |
| `tests/board_linux.sh` | memory map, ACPI, SMBIOS and SMM of the image with a real Linux kernel. Needs a disk image, see the script |

The emulator needs values of your board in `baseline/`. These files hold serial numbers, so they are not here:

```sh
sudo lspci -xxxx > baseline/lspci-xxxx.txt
sudo lspci -vvv  > baseline/lspci-vvv.txt
cat /proc/cpuinfo > baseline/cpuinfo.txt
sudo rdmsr ...    # baseline/msr-cpu0.txt, one "address value" per line, for the MSRs emu.py asks for
sudo cp /sys/firmware/acpi/tables/IVRS baseline/acpi/
```

What it cannot show: RAM training, PCIe training, whether the PSP and the power controller accept something, and anything electrical.

## On the board

Do not test with your real system. Make a copy of it and start that:

```sh
btrfs subvolume snapshot / /mnt/@b550-test      # or a second small installation
```

In the copy: no home, no data drives in `fstab`, no timers that write to `/boot`, a unit that saves `dmesg` early, and one that restarts the PC
when the pump stands still or the CPU gets too hot. Give it an own entry in the boot menu.

Let systemd take over the watchdog there (`RuntimeWatchdogSec=60`, module `sp5100_tco`). Otherwise the hang guard resets the board
after 240 s, also a good start.

## Score

```sh
tools/score.py run stock.json          # once, under the stock BIOS
tools/score.py run now.json            # under coreboot
tools/score.py compare stock.json now.json --fast
```

One line per item, PASS or FAIL: every drive with its speed, network, every USB controller, graphics driver, monitors, sound, threads,
boost clock, RAM, temperatures, fans, PCIe links, new kernel errors, failed services. A version counts as done when every line passes in three starts in
a row. A rare fault needs far more: one that comes once in 47 starts is only ruled out after about 140 good ones.
