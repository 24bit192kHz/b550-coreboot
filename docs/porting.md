# A similar board

The method works for AM4 boards with a 32 MiB chip and a Zen 2 or Zen 3 CPU. The code here fits one board.
Expect weeks, and have an external programmer with a probe that fits the chip.

## What carries over, what does not

| Part | Other B550 Gigabyte board | Other AM4 board |
|---|---|---|
| Vermeer SoC code (Knogle) | yes | yes |
| Boot switch idea, installer | addresses change | addresses change, 16 MiB chips have no room |
| Lanes, resets, GPIO | read from its BIOS | read from its BIOS |
| Start watch, fan chip, voltage controller | check each | probably different |
| Chipset setup | same chipset only | different |
| Register groups in `io_die_regs.h` | compare with a trace | compare with a trace |

Never copy a register value from here without finding it in your own stock BIOS.

## Steps

1. **Identify.** Chip type, size, package and voltage. Board revision. CPU stepping.
2. **Back up.** Two equal reads. A copy on another computer. Test the way back before you need it.
3. **Check the fuse.** If Platform Secure Boot is locked to the board vendor, stop here: the PSP will refuse your image.
4. **Map the chip.** `tools/chip_map.py`, `tools/amd_dirs.py` and UEFIExtract. Find the PSP directories for your CPU
   and free space of about 1 MiB in the half of the chip your CPU uses.
5. **Read the board tables.** `tools/cpm_tables.py` prints lanes, resets and clocks from the stock BIOS. A schematic of a sibling board helps.
6. **Record the stock BIOS.** Save CPUID, MSRs, PCI config space, GPIO and ACPI tables under Linux. Run the stock BIOS in an emulator with
   these values and record every register write **with its order**.
7. **Prove that you can write.** One empty block, erase, program, erase, compare the whole chip.
8. **Keep the stock BIOS bootable.** Put coreboot next to it and make the stock BIOS the default for every start you did not ask for.
9. **Add the nets first:** a watchdog that resets a hang, marks in CMOS, a log that survives a reset. Without them each failure is a black screen
   that teaches nothing.
10. **Smallest image first.** Slow links, no tuning. Then compare with the stock recording and add groups that can be switched on
    one at a time.
11. **Score each start** against the stock BIOS, see [testing](testing.md).
12. **Then power off and cold starts.** Everything the stock BIOS left in the hardware is gone there. Watch the fans.

## What cost us starts

- Values were right and the order was wrong. The recording's order counts.
- An explanation that fits one log is a guess. Check it against all logs, and against a device that works under the same conditions.
- The emulator repeats what you believe. When a wrong theory was built into it, it confirmed the theory.
- A setting that fails may miss its neighbours. List what the stock BIOS writes right before and after it.
- When a combination fails, repeat that combination for its log, not a smaller one.
- "Works after a restart" says nothing about a cold start.
- Kconfig defaults are differences to the stock BIOS too.
- Some failures were made by the test scripts. Look there first.

## Before each write

Write down the cause, the log line that shows it, and what the next start will show if you are right. If it shows something else,
collect more data before the next write.
