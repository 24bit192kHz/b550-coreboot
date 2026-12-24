# A similar board

For somebody who wants coreboot on another AM4 board and has done firmware work before, or wants to learn it. Expect weeks. The code runs on one
board so far, so the first other board will find things that this page does not know.

## Does it fit?

| Your board | Chance |
|---|---|
| B550, Ryzen 5000 desktop processor (Vermeer) | good: processor and chipset code can be used as it is |
| B450, X470, X370, A520, X570 with Vermeer | processor code yes. The chipset driver knows the B550 only. For B450 see [coreboot-msi-ms7b86](https://gitlab.com/Scada04/coreboot-msi-ms7b86) |
| Ryzen 3000 (Matisse) | the I/O die is the same, but cores, SMU firmware and power tables differ. Not supported |
| Processors with graphics, AM5 | no |

**Stop if the processor is locked to a board vendor** (Platform Secure Boot, common in PCs from Lenovo, HP and Dell). It refuses an image that the vendor did not sign.

The way of installing used here, coreboot next to the vendor BIOS, needs a 32 MiB chip with about 1 MiB of free space in the half that your processor uses. With a
16 MiB chip you need a complete image and an external programmer from the first start on. No complete image of this port was ever started.

## What you can reuse

| Part | Reuse |
|---|---|
| `src/soc/amd/vermeer`, `util/amdfwtool` | the code, unchanged. For a complete image look at `Makefile.mk`: the numbers of the RAM settings and microcode entries (`bios_60_1_0`, `bios_68_1_0`, `bios_68_1_8`, `bios_66_0_0`, `bios_66_0_3`) are those of F20c. `tools/amd_dirs.py` lists yours |
| `src/drivers/amd/promontory19` | on B550. Tried on one board: the USB port mask and map are the values of its vendor BIOS, and what each bit means is not known |
| `src/superio/ite/it8688e` | if your board has this chip. coreboot supports many others |
| `src/mainboard/gigabyte/b550_aorus_elite_v2` | as a pattern. Each value is from this board |
| `dual/` in the branch `board`, `hook/`, `tools/make_dual.py`, `tools/b550_flash.py` | the idea. Every address in them belongs to BIOS F20c of this board, and `pump.c`, `start_watch.c`, `ram.c` and `tuning.c` drive chips of this board: take them out of `dual/Makefile.mk` first, and `start_watch_answer()` out of `bootblock.c`. For a Vermeer B0, put `a210` in place of every `a212` in that file |
| `tools/board_tables.py`, `tools/amd_dirs.py` | any AM4 BIOS file. `amd_dirs.py` needs the plain content of the flash, without a header in front |

## Where each value comes from

Copy the board folder, rename it, and replace the values one file at a time. The branch `upstream` makes a complete image, built as in the
[README of the fork](https://github.com/24bit192kHz/coreboot#build). To start next to your vendor BIOS, work on `board` and change the addresses in `dual/`, `hook/hook.h`, `tools/make_dual.py` and
`tools/b550_flash.py` too, and in the write filter of flashrom: `tools/b550_dual_fence.h` and its copy in `tools/flashrom-1.8.0-dual.patch`. Then delete `tools/bin/flashrom-cb` and
`tools/bin/flashrom-install` and run `./setup.sh`.

**Before the first build, take `vrm.c` out of the `Makefile.mk` of the board.** It writes to any PMBus 1.3 controller at I2C bus 2, address 0x60, and its load lines are for 12 and 16 cores.

| File | Values | Source on your board |
|---|---|---|
| `ports.c` | lanes, root port and reset GPIO of each PCIe link | `tools/board_tables.py BIOS --c` |
| `mainboard.c`, GPIO table | function, direction and level of each pin | the same command, then compare with `/sys/kernel/debug/gpio` under the vendor BIOS |
| `mainboard.c`, interrupts | routing | can stay |
| `devicetree.cb`, power | `tdp_w`, `ppt_w`, `tdc_a`, `edc_a`: limits of the board | the power table that the vendor BIOS sends to the SMU with message 0x10. There is no ready tool for it: here the vendor's module ran in an emulator |
| `devicetree.cb`, power | `cpu_full_scale_a`, `soc_full_scale_a`: the current at which **your** voltage controller reports its highest value | the same table. With a wrong value the SMU misreads the current, and the current limits do not protect anything |
| `devicetree.cb`, USB | `usb2_port_count`: USB 2.0 ports of the CPU in use | `lsusb -t` and the connectors of the board. 0 keeps the default |
| `devicetree.cb`, bridges | which internal devices the vendor hides | `lspci -tv` under the vendor BIOS. **A SATA controller that the vendor hides must stay hidden**: the first access froze this board |
| `devicetree.cb`, Super I/O | chip, monitor address, fan outputs | `sensors-detect`, the kernel's `it87` or `nct6775` driver, print on the chip |
| `vrm.c` | voltage controller | print on the chip. Add the file back only with the writes that your vendor BIOS makes |
| `hda_verb.c` | codec and pins | `/proc/asound/card*/codec*`, `util/autoport` in coreboot |
| `Kconfig` | flash size | 16 MiB (`BOARD_ROMSIZE_KB_16384`), also with a 32 MiB chip: the image is one half |
| `Kconfig` | EFS SPI mode, speed, Micron flag | bytes 0x47, 0x48 and 0x49 of the Embedded Firmware Structure, in the line that `tools/amd_dirs.py` prints below `=== EFS`. In a 32 MiB file take the second one, `0x1020000` |
| `VERMEER_VENDOR_BIOS` | RAM settings, AMD's firmware | the BIOS file **for your exact board**. The RAM settings in it describe your slots |

Never copy a register value from here without finding it in the vendor BIOS of your own board.

## Example: read the board tables

AMD's firmware keeps lanes, resets and pins in tables inside the vendor's boot image. `board_tables.py` finds the image for Ryzen 3000 and 5000 in a BIOS file and
prints them, also as C code:

```sh
tools/board_tables.py B550MAORUSELITE.F17          # all tables
tools/board_tables.py B550MAORUSELITE.F17 --c      # for ports.c and mainboard.c
```

Results for eight B550 boards, from the BIOS files on the vendors' websites:

| Board | x16 slot, 00:03.1 | M.2 of the CPU, 00:01.1 | Chipset, 00:01.2 |
|---|---|---|---|
| Gigabyte B550 AORUS ELITE V2 (F20c) | lanes 16-31, GPIO 136 | 0-7, GPIO 3 | 8-11, GPIO 140 |
| Gigabyte B550 AORUS PRO (F14) | the same | the same | the same |
| Gigabyte B550M AORUS ELITE (F17) | the same | the same | the same |
| Gigabyte B550M DS3H (F17) | the same | the same | the same |
| MSI MAG B550 TOMAHAWK (7C91vAL) | the same | 0-3, **GPIO 138** | the same |
| MSI MAG B550M MORTAR (7C94v1I) | the same | 0-7, **GPIO 138** | the same |
| ASUS TUF GAMING B550-PLUS (3611) | the same | 0-7, **GPIO 138** | the same |
| ASRock B550M Pro4 (3.40) | the same | 0-7, **GPIO 138** | the same |

Only the first row was confirmed on hardware. The other rows are what the tables say.

An image can hold several sets of tables, one for each kind of processor. `--c` takes the set with a link at lanes 16-31. Pins whose function has another name in
coreboot are printed as a comment.

Files for 32 MiB chips hold two BIOSes. The lower half is for the first Ryzen generations and has other lanes and pins. The tool reads the upper one.

## Steps

1. **Identify** the flash chip (type, size, package, voltage), the board revision, the processor stepping, the Super I/O, the voltage controller.
2. **Back up.** Two equal reads, a copy on another computer. Write the backup back once with the programmer, before you need it.
3. **Record the vendor BIOS** while it runs: `lspci -xxxx`, `lspci -vvv`, ACPI tables, `/sys/kernel/debug/gpio`, `dmidecode`, MSRs of each thread, sensors, codec. You will compare
   against these files for weeks. Do not read unknown registers in a loop: it froze this board.
4. **Read the board tables** and write `ports.c` and the GPIO table.
5. **Find out what else the vendor BIOS talks to:** devices on the SMBus, the Super I/O, a controller for RGB or a flash button. On this board one of them resets the PC after 20 s if
   the firmware does not answer it, see [findings.md](findings.md).
6. **Get output.** Most of these boards have no serial port. The log in the flash and the marks in CMOS are in `dual/flash_log.c` and `dual/crumbs.c` of the branch `board`, see
   [debugging.md](debugging.md). First check in your backup that the 512 KiB at `LOG_START` are empty, or move them. The tools for this board refuse others by name.
7. **Add a net:** a watchdog that ends a hang, and a way back that does not depend on your code.
8. **Make the smallest image** that reaches the payload. No tuning.
9. **Fans before load.** Check that fans and pump turn in the first minute. Set up the fan chip in this order: sensor, valid temperature, curves.
10. **Compare with your files from step 3** and fix all differences you can explain in one batch. Kconfig defaults are differences too.
11. **Score each start**, see [testing.md](testing.md). Ten good starts in a row show more than one perfect one.
12. **Then power off and start from power off.** What the vendor BIOS left in the hardware is gone there.

## What cost the most starts here

- Values were right and their order was wrong. The vendor BIOS writes in a certain order for a reason.
- An explanation that fits one log is a guess. Check it against all logs, and against a device that works.
- The emulator repeats what you believe. A wrong assumption built into it confirms itself.
- "Works after a restart" says nothing about a start from power off.
- A test of one minute does not see an error that comes after five. Read the machine check registers too.
- Some failures were made by the test scripts. Look there first.
- A fault that comes once in 47 starts is ruled out only after about 140 good ones.
- One change per start, unless each one leaves its own line in the log.

Before each write to the chip, note the cause, the log line that shows it, and what the next start will show if you are right. If it shows something else, collect more data before
the next write.

## Sending it to coreboot

New boards belong in coreboot itself, not in a fork. Read its [contribution guide](https://doc.coreboot.org/contributing/index.html) and
[AGENTS.md](https://github.com/coreboot/coreboot/blob/main/AGENTS.md). Six changes for Vermeer (98211 to 98216) are in review, and the branch `upstream` builds on them.
