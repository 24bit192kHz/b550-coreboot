# The patches, in plain words

46 patches, in this order. Each is under 300 lines, builds, and passes coreboot's style check. For each one: what is wrong or missing, what the patch does, how we know it works.
The patches of other people (4, 26, 36 to 42) keep their name and sign-off. You only sign that you pass them on.

## Bugs in coreboot that also hit other boards (can go up first, alone)

**1. Write the resizable BAR size to its own field**
1. A graphics card can show its whole memory through one window, if the firmware tells it how big the window should be.
2. coreboot reserves the space but writes the size into a part of the register that cannot be written.
3. So the card stays at 256 MB, and the reserved space is wasted.
4. The patch writes the size into the right part.
5. Tested: your card shows 16 GB instead of 256 MB.

**2. Fix the interrupt swizzle table**
1. Devices behind a bridge share four interrupt lines, and the lines are swapped in a fixed pattern.
2. Two rows of AMD's table for this pattern were exchanged.
3. Linux then waits for an interrupt on the wrong line.
4. The patch swaps the two rows.
5. Tested: the sound device gets its old-style interrupts on the line the table names now.

**3. Wait for the APMC issuer to enter SMM**
1. Linux can ask the firmware for something by writing a command. All 32 threads then stop and one of them answers.
2. That one looks for the thread that asked. If it is late, nobody is found and the request is lost.
3. Intel boards got a fix for this earlier, AMD boards did not.
4. The patch waits up to 1 ms for the late thread.
5. Tested: 106 of 1984 requests were answered before, all 1984 after.

**4. Add CUSTOM_AP_START** (by Arthur Heymans)
1. Normally all other cores are started with one signal.
2. Your processor ignores that signal. Its cores wait for another chip part, the SMU.
3. The patch lets a processor bring its own way to start the cores.
4. Nothing changes for other boards.
5. Only the last paragraph of the message was dropped, because coreboot does that part already.

## The processor

**5. Add more AOAC devices**: the older AMD processor Picasso has the same power switches as yours, but three were missing in the list. Adds three lines.

**6. Add the stages before ramstage**
1. The AMD security processor (PSP) has already set up the memory when coreboot starts.
2. So the first steps are small: find the end of the memory, switch on the serial port and the internal buses.
3. Your processor has the same input/output part as Picasso, so its files are used instead of copies.
4. All internal buses stay on, because Gigabyte's BIOS hangs if it finds one of them off.
5. No board uses this code before patch 15.

**7. Set up the FCH and the PCI windows**
1. Sets the address ranges for the cards and the basic settings of the input/output part.
2. Switches on the clock that the fan chip needs.
3. Also contains the fix for the freeze we looked for so long.
4. After a reset, one thread of a core could switch its cache off while the other kept using it. Linux then hung in about half of the starts.
5. One bit makes both threads act together.

**8. Add SMM support**
1. Restart and power off go through a small program in protected memory.
2. AMD's shared code asks the SMU to switch off, but your processor's SMU does not do that.
3. The patch lets the input/output part switch off by itself.
4. Without it, power off would hang.
5. Tested: three power offs with this version (starts 187, 192 and 194), the clock switched the PC on again and every check passed.

**9. Start the APs**
1. The other 31 threads wait until the SMU releases them, one bit for each.
2. They start in an old 16-bit mode at a fixed place.
3. A short piece of code there sets up access to the memory and jumps into coreboot's normal start code.
4. Aleksandre Todadze found the registers, and the message says so.
5. Tested: 32 threads.

**10. Configure the cores**
1. Gigabyte's BIOS changes about 25 settings in each core that AMD does not explain publicly.
2. The patch sets the same ones, with the names that Oxide and AMD published for related processors.
3. Bits without a public name are marked UNKNOWN.
4. They affect speed and sleep states. Two bits stay different on purpose, as in Oxide's code.
5. Tested: apart from those two bits, all 32 threads have the same values as under the stock BIOS.

**11. Set up the machine check banks**
1. The processor notes hardware errors in "machine check banks", and Linux reads them every five minutes.
2. Without this patch Linux reports one harmless, corrected PCIe error after every start, always from the same place.
3. Gigabyte's BIOS hides this error and a few similar ones. The patch hides the same ones, one table line per unit of the processor.
4. Real errors are still reported: only the bits in that table are switched off.
5. Tested from Linux: with these settings the message stays away, without them it comes back.

**12. Set up the I/O die**
1. The I/O die connects memory, PCIe and the devices inside the processor.
2. It must know how much memory there is, or devices cannot write to it.
3. The patch also routes interrupts and hides connections without a device.
4. It tells the memory protection unit (IOMMU) where the input/output part sits.
5. Tested: every device has its own protection group, as under stock.

**13. Add ACPI tables**: tables that tell Linux what is in the PC. Uses AMD's shared ones. The internal buses are left out on purpose: Linux would switch them off, and Gigabyte's BIOS hangs at the next start then.

**14. Route the interrupts of the FCH**: gives the interrupt lines names for the log and writes the board's choice into the chip.

**15. Add B550 AORUS ELITE V2**
1. Your board itself: name, flash size, pins, interrupt lines.
2. Pin 26 keeps all cards in reset until it is released.
3. The pins for the card slot and the drive slot are handled one by one.
4. From here on, the code is built for a real board.
5. Everything else on the board follows in the patches below.

**16. Set up the PCIe ports**: settings for speed, signal quality, error reporting and power saving that the training firmware does not make itself.

**17. Describe the interface of the DXIO firmware**: the "language" of the firmware that trains the PCIe connections. Only names and structures, no action.

**18. Train the PCIe links**
1. Tells that firmware which lanes go to the graphics card, the drive and the chipset.
2. Follows its steps and releases the resets when it asks for it.
3. Slots without a card are switched off.
4. If a step takes too long, it stops with a message instead of hanging.
5. Tested: graphics card with 16 lanes and drive with 4 lanes, both at Gen4.

**19. Train the link to the chipset**: this connection must come first, start slowly and is switched to full speed once the chipset has its own firmware. Same as Gigabyte does.

**20. Start the power management**
1. Without it, all cores stay at their start clock and never boost.
2. The patch gives the SMU the limits of your board (power, current) and switches on its functions.
3. Core sleep starts last, because the calibration needs all cores awake.
4. The numbers are those of Gigabyte's BIOS.
5. Tested: 4.94 GHz on one core, 4.42 GHz on all. Stock reaches 4.92 to 5.00 and 4.40 to 4.45.

**21. Add the generic PCC subspace structure** and **22. Let an SoC generate its CPPC entries**: two small additions to coreboot's shared code, needed for patch 22.

**23. Offer CPPC**: lets Linux choose the clock of each core directly and know the best cores. Aleksandre Todadze found the registers.

**24. Describe the memory modules**: the list of your RAM modules for tools like `dmidecode`. Read from the copy the PSP made.

**25. Start the USB controller of the CPU**: the four fast USB ports of the processor stay in reset until the SMU starts them.

## The B550 chipset

**26. Load Promontory firmware from the flash** (by Michał Żygowski): finds the chipset's firmware in the flash chip.

**27. Load the firmware of the B550 chipset**
1. The chipset has a small processor but cannot store its program.
2. After every reset the program has to be loaded again, or the USB ports are dead.
3. The patch copies it over, starts it and checks that it runs.
4. The names come from a public study of the same chip family.
5. Tested: the devices you have connected work in GRUB and Linux. Not every single port was tried.

**28. Hide PCIe ports without a device**: the chipset shows ten ports even when most are empty. The empty ones are hidden, so that device numbers are the same after power on and after a restart.

**29. Documentation of the chipset**: there is none in public. One page: what we use and how it was found.

## Fans, voltage, sound

**30. Support separate fan curves**, **31. Read the temperature of AMD CPUs**, **32. Add IT8688E**
1. The fan chip on your board was not supported.
2. It is close to older chips of the same maker, so the shared code is extended instead of copied.
3. New: curves with three points for each fan, and reading the processor's own temperature sensor.
4. Safety: if there is no temperature, the fan runs at full speed instead of stopping.
5. Tested: the chip shows 59 degrees when the processor's own sensor shows 59.25, and the fans follow it.

**33. Control the fans**: your fan curves, and the pump at full speed. Also selects the control type that does not make the fans tick.

**34. Set up the voltage controller**
1. The controller for the processor voltage forgets its settings when the power goes off.
2. Without them the voltage under load is not what the processor expects.
3. The patch writes Gigabyte's settings back before the processor gets fast.
4. Five of the settings have no public meaning, and the patch says so.
5. Tested with an earlier version after a real cold start: wrong values before, Gigabyte's values after.

**35. Enable the onboard audio**: the sound chip and its connectors. Linux finds and uses it as under stock; nobody has listened at each connector.

## AMD's firmware

**36 to 40** (by Michał Kopeć), **41** (by Michał Żygowski), **42** (by Michał Kopeć): teach coreboot's packing tool about your processor and the B550. Adapted to today's coreboot. What was changed stands in brackets in each message.

**43. Extract the firmware files**: takes the single AMD parts out of a BIOS file.

**44. Build the PSP firmware from the vendor BIOS**
1. AMD's closed parts for your processor are not in coreboot's collection.
2. So the build takes them out of the BIOS file from Gigabyte's website. You give it the path.
3. Only the parts that your processor needs are taken.
4. Checked: each part is the same as in Gigabyte's file, only the memory settings are padded with empty bytes.
5. **Never started on the real board.** The message says so. That needs your yes.

**45. Documentation of the processor**, **46. Documentation of the board**: what is public, with sources, and what was tested.

## Before you send anything

1. Read the message and the change. If you can't explain a patch, don't sign it: tell me, and I rewrite it.
2. Test what the `TEST=` line says if you can. It is a promise in your name.
3. `git commit --amend --reset-author -s` for your own patches. For the patches of other people only `-s`, never `--reset-author`.
4. Ask Fabian Druschke first. This series sits on six open patches (98211 to 98216) that Aleksandre Todadze wrote and Fabian Druschke uploaded. Both work on the same processor.
5. coreboot's rules (`AGENTS.md` in the tree): commit messages never name an AI tool, and answers to human reviewers are written by you, not by an AI. I never send anything.
