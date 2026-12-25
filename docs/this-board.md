# Gigabyte B550 AORUS ELITE V2

From an empty folder to coreboot as the daily BIOS. Read the page to the end before you start.
Commands run on the board itself, in the folder of this repository. `sudo` marks those that need root.

## 1. Check that it fits

| | Must be | How to see it |
|---|---|---|
| Board | rev 1.0. Rev 1.1 has the same BIOS files but is untested | printed on the board, lower left corner. Rev 1.2 and later have a 16 MiB flash chip: stop |
| Processor | Ryzen 5000 desktop without graphics. Only the 5950X is tested | `lscpu` |
| BIOS | F20c, set up the way you want it, with XMP | `cat /sys/class/dmi/id/bios_version` |
| System | x86-64 Linux with systemd. Tested on an Arch-based one | |

Other BIOS versions have the vendor image at other addresses. The installer refuses them.

Before you go on, have:

- an external programmer (CH341A or similar) **with a 1.8 V adapter and a WSON-8 probe**. The chip has no legs, so a clip does not hold;
- a second computer that keeps a copy of the backup and can drive the programmer;
- a backup of your data.

## 2. Rules

1. Never run stock `flashrom -p internal` on this board, not even to read. Version 1.8.0 has no 4-byte addressing for this
   chipset, so it switches the address mode of the chip while the BIOS uses it. Use the builds in `tools/bin`.
2. Read twice and compare before every write. If the reads differ, stop.
3. The flash chip runs at 1.8 V. A CH341A without the adapter puts 3.3 V on it.
4. Do not suspend while a start of coreboot is armed.
5. Do not clear the CMOS after a failed start before you have read the marks (step 9).

## 3. Get the sources and your own files

```sh
# Arch Linux. Other distributions: the same programs, setup.sh names each one that is missing
sudo pacman -S --needed base-devel git meson ninja nasm acpica python curl pciutils rsync openssh flashrom mtools cpio grub

git clone https://github.com/24bit192kHz/b550-coreboot && cd b550-coreboot
./setup.sh
```

It downloads about 3 GB, builds coreboot's cross compiler and four restricted builds of
flashrom. Nothing is installed outside this folder.

Then put two files in place:

| File | From |
|---|---|
| `official/B550AORUSELITEV2.F20c` | BIOS F20c for rev 1.0 from Gigabyte's support page, unpacked. sha256 `c86d278a4c4527a6e51d346f240a18802c053cbc9fe1a7ca859cb6f2e47b2293` |
| `dumps/factory-F20c-live.rom` | your own flash chip, read as below |

```sh
sudo tools/bin/flashrom-readonly -p internal -c MX25U25643G -r read1.rom
sudo tools/bin/flashrom-readonly -p internal -c MX25U25643G -r read2.rom
sudo cmp read1.rom read2.rom && sudo install -o "$USER" -m 600 read1.rom dumps/factory-F20c-live.rom && sudo rm read1.rom read2.rom
(cd dumps && sha256sum factory-F20c-live.rom > SHA256SUMS)
(cd official && sha256sum B550AORUSELITEV2.F20c > SHA256SUMS)
./setup.sh      # again: unpacks the vendor's boot image from the backup
```

The RAM settings (XMP) are part of this backup. AMD's firmware applies them before coreboot runs. To change them later, change them in
the vendor's setup. The installer keeps the settings area of the chip as it is. Neither coreboot nor Linux can change the timings: after the
RAM training the memory controller ignores writes to its timing registers (tested on this board with the unused field tRFC4, register 0x50260).
Both BIOSes read the same settings, so timings that do not train stop both.

**Copy `dumps/factory-F20c-live.rom` to another computer now.** It is the only file that brings your board back exactly as it was.

## 4. Look at the settings that are built in

coreboot does not read the vendor's setup. These values are in the code and are those of the author's PC:

| Setting | File in `src/coreboot/src/mainboard/gigabyte/b550_aorus_elite_v2/` | What to check |
|---|---|---|
| Fan curves | `devicetree.cb` | CPU_FAN, SYS_FAN2 and SYS_FAN3 follow a temperature, SYS_FAN1 and CPU_OPT run at full speed |
| Check of the water pump | `dual/pump.c` | expects a pump on **CPU_OPT**. If nothing with a speed signal is connected there, remove the line `ramstage-y += pump.c` from `dual/Makefile.mk`. Otherwise each start waits up to 8 s and the fans run without their curves |
| Fan type | `mainboard.c`, GPIO 5, 21, 135, 138, 141 | every header is set to PWM, whatever the vendor's setup says. Fans with 3 pins run at full speed |
| Load line of the voltage controller | `vrm.c` | the vendor's "Standard" setting for processors with 12 and 16 cores |
| Processor stepping | `dual/Makefile.mk` | takes microcode for revision `0xa212` (5950X stepping B2). A Vermeer B0 needs `a210` in place of every `a212` in that file |
| Power limits, Curve Optimizer | `dual/tuning.c` | **off**. The numbers belong to one processor and can crash another one |

Your changes stay until a new version of this repository needs another commit of coreboot. Then `setup.sh` stops and tells you how to keep them.

## 5. Build and test

```sh
./build.sh dual             # -> out/b550-dual-32M.rom
sudo tools/save_baseline.sh # once, for the emulator: register values of your PC. Only reads
tests/prepare.sh
tests/round.sh a build/round
tests/round.sh b build/round
```

`build.sh` never touches the flash. Its last step proves that only the switch and one jump differ from your backup outside of coreboot's own areas.
If you changed fan curves in step 4, the test `faults` reports `FAN CURVES WRONG`: it knows only the curves
in the repository. With other cards or drives behind the chipset than in the author's PC, it reports `CHIPSET PORTS WRONG` in the runs `cold`, `notemp` and `nopump`. Every other message counts. See [testing.md](testing.md).

## 6. Recovery: prepare the way back

```sh
tools/make_kit.sh user@other-computer:b550-recovery-kit
```

This copies the backup, the image and the tools into that folder, makes it private, and compares the copies. With the programmer, power supply unplugged, battery
left in:

```sh
flashrom -p ch341a_spi -c MX25U25643G -r read1.rom
flashrom -p ch341a_spi -c MX25U25643G -r read2.rom
cmp read1.rom read2.rom
flashrom -p ch341a_spi -c MX25U25643G -w factory-F20c-live.rom
```

Do the two reads once now, while the board still works. Gigabyte's Q-Flash Plus button is a second way. It was not tried with this image in the chip.

## 7. Install

Under the vendor BIOS:

```sh
sudo tools/b550_boot.py mark            # does the vendor BIOS leave our CMOS bytes alone?
sudo reboot
sudo tools/b550_boot.py markcheck

sudo tools/write_test.sh --run          # writes one empty block and erases it again
sudo tools/b550_flash.py install --plan # shows the steps, writes nothing
sudo tools/b550_flash.py install        # about 5 minutes
sudo reboot                             # the vendor BIOS must start as always
sudo tools/b550_boot.py check
sudo reboot
sudo tools/b550_boot.py status          # must say that the image in the chip is good
```

`install` is the dangerous step. It first copies Gigabyte's own image to the free end of the chip and points the directories there, then rewrites
the original place, then points back. Before it writes, it prints a line that you have to type. After each step the chip holds a vendor BIOS that starts, except while the one 4 KiB directory block
of this processor is rewritten: twice, well under a second each. If it is interrupted, run the same command again. It continues.

## 8. First start

The kernel module `sp5100_tco` must load at boot, because coreboot starts a watchdog that resets the board after 240 s. The module takes it over.
Some distributions block it:

```sh
grep -r 'blacklist sp5100_tco' /etc/modprobe.d /usr/lib/modprobe.d
echo sp5100_tco | sudo tee /etc/modules-load.d/sp5100_tco.conf
```

If the first command names a file, copy that file to `/etc/modprobe.d` under the same name and delete the line there. After a restart, `lsmod | grep sp5100_tco`
must show the module.

Use a second installation or a snapshot for the first starts, not the system you need. Then:

```sh
sudo tools/start_once.sh uefi
```

This arms coreboot for exactly one start and restarts. coreboot then runs a UEFI (edk2), which starts `\EFI\GRUB\grubx64.efi`, or `\EFI\BOOT\BOOTX64.EFI` if there is none.
`sudo tools/start_once.sh menu` shows the UEFI's own menu instead. The board resets after four minutes there, because no Linux takes over the watchdog.

- **Look at the fans first. Pump and fans must turn before there is any load.**
- Nothing on the screen for 5 minutes, or anything odd: press reset. The vendor BIOS starts.
- Fans tick for more than 15 s without a picture: press reset once. If they still tick, hold the power button until the PC is off.
- `cat /sys/class/dmi/id/bios_vendor` prints `coreboot` when it worked.

Without `uefi`, coreboot starts GRUB directly. That is faster, but the screen stays dark until Linux has its graphics driver. This GRUB
uses the first `/grub/grub.cfg` or `/boot/grub/grub.cfg` that it finds, on NVMe, then SATA, then USB. It reads **FAT and ext4 only**, on NVMe and SATA drives with a **GPT**, so menu, kernel and initramfs must be on
such a partition: no btrfs, XFS, LVM or LUKS.

A restart hides faults, because the hardware keeps values of the vendor BIOS. Test power off and a start from power off on their own, with a hand on the
power button.

## 9. When it does not start

| What you see | What to do |
|---|---|
| Dark screen after `start_once.sh` | press reset, the vendor BIOS starts. Then see below |
| The vendor BIOS does not start either | switch the power supply off for 10 s. If that does not help, use the external programmer with the commands of [step 6](#6-recovery-prepare-the-way-back) |

Under the vendor BIOS:

```sh
sudo tools/read_crumbs.py           # how far the last start got
sudo tools/b550_flash.py log        # its messages
```

[debugging.md](debugging.md) explains both, [findings.md](findings.md) lists known faults with their causes.

## 10. Daily use

This mode uses GRUB directly, without the UEFI. Try that first: `sudo tools/start_once.sh` under the vendor BIOS. Then:

```sh
sudo tools/keep_coreboot.sh on      # a clean restart or power off is followed by coreboot again
sudo tools/keep_coreboot.sh stock   # the vendor BIOS next time
sudo tools/keep_coreboot.sh off
```

Each clean shutdown arms coreboot for one start. After a hang, the reset button or a power failure, the vendor BIOS starts, and stays until you start
coreboot again.

Compare coreboot with the vendor BIOS before you rely on it: [testing.md](testing.md#comparison-with-the-vendor-bios).

The log area in the chip holds about nine starts, then coreboot stops writing. `sudo tools/b550_flash.py clear-log` empties it.

## 11. Update and remove

```sh
git pull && ./setup.sh
./build.sh dual && sudo tools/b550_flash.py update      # writes only coreboot's own area
sudo tools/b550_flash.py uninstall                      # puts your backup back in every block that was used
```

Switch daily use off before both (`sudo tools/keep_coreboot.sh off`), and try a new build with `start_once.sh` before you switch it on again. Run `make_kit.sh`
after an update, so that the other computer has the new image. Uninstall before you update the vendor BIOS.

## A complete image without the vendor BIOS

`./build.sh full` builds one: Gigabyte's lower half, which other processors use, and coreboot with AMD's firmware in the upper half. It needs only Gigabyte's file.
Every part of AMD's firmware in it was compared with Gigabyte's image. **Nobody has started such an image.** The tools here
do not install it. If you try it, write it with the external programmer and expect to write the backup afterwards.
Read the differences in [blobs.md](blobs.md) first.
