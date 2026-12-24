# Goals: what people want from coreboot, and where this board stands

Read on 2026-12-23: the coreboot Discord (all channels up to 2026-09-12; the raw file of #general is cut off in August 2025, its later posts
come from the search index), coreboot's code review, and the web. Names are Discord or Gerrit names.

## The goals people name

1. **Open RAM setup.** The only thing called "the holy grail" in the Discord (mkukri, 2023-01-31, about Intel). Volunteers did it for Intel
   Sandy Bridge, Ivy Bridge and Haswell; in March 2026 Th3Fanbus started a desktop Broadwell without Intel's code.
2. **No vendor code on the main processor.** On AMD that means without AGESA or its wrapped form (FSP).
3. **Everything works as under the vendor BIOS:** sleep, all ports, full link speeds, graphics cards, Resizable BAR.
4. **Being part of official coreboot,** so it stays alive when one person stops.
5. Extras: TPM and Secure Boot, a settings menu, RAM and CPU tuning, fast start.

## AMD desktop boards

| Port | CPU | State, by its own description |
|---|---|---|
| ASRock X370 Killer (hanetzer, 2023) | Picasso APU only | Linux only went on when a USB device was plugged in again; no picture from the board, chipset USB dead. Needed a patched AMD file. Last change November 2023, never merged |
| MSI B450 Gaming Plus (Scada04, active) | 5950X | drives, USB, network, graphics at Gen3, fan curves, RAM menu; TPM as an experiment. Sleep not tested |
| MSI B450 Tomahawk Max II (Knogle, active) | 5950X | shares that code. **Our board started from this tree** |
| ASRock Rack B565D4 (Knogle, alpha) | 5600X and others | runs Proxmox. Open: chipset link at Gen3, full power management, sleep |
| MSI B850-P, AM5 (3mdeb, July 2026) | 8000G only | Linux and Windows 11, TPM, Secure Boot, on AMD's openSIL. No Ryzen 7000 or 9000 desktop chips. Known faults: WiFi sometimes gone, power state after an outage. Ready images only with a paid PC |
| **This board** | 5950X | 54 of 54 checks against the stock BIOS (`tools/score.py`), ten starts in a row, SSD and graphics card at Gen4, chipset at Gen3, Resizable BAR, the stock BIOS stays as the way back |

Six patches for this CPU family by Aleksandre Todadze and Fabian Druschke wait in coreboot's review since 2026-12-17 (98211 to 98216).
3mdeb sent tool patches for it in April (92321 to 92328), not merged either.

## The walls, and ways around them

| Wall | What was tried | What is left for us |
|---|---|---|
| RAM setup runs on AMD's security processor, from files signed by AMD | openSIL: does not do it, and is planned for new chips, not old ones. A flaw in the start ROM allows own code on the 14 and 12 nm Zen chips (mkukri, 2024), not on this 7 nm one. A voltage glitch works on Zen 3 (TU Berlin, shown on EPYC): extra wires, and 46 minutes per success on average | no practical way today. The settings that AMD's code reads can be changed (the B450 port has a menu for it). Stock reads the same ones here, so not without a way to undo it |
| Sleep (S3) | no port for this CPU reports it working | possible, a project of its own: second path through the start, saved state for every device. Try it in the emulator first |
| TPM | works in the B450 port as an experiment | the code can be taken over. It writes to the chip area stock uses too, so a separate area is needed first |
| Settings menu | B450 port has one | can be taken over; must forget its values after a hard reset |
| Official coreboot | the X370 port stopped with its author | first the Resizable BAR fix below, then our board after the six patches are in |

## What we could give back

- `patches/upstream-rebar-size.patch`: coreboot writes the size of a Resizable BAR into the wrong bits, so the card stays small. Checked in
  main on 2026-12-23: still there. Dasharo and Discord users report trouble with Resizable BAR; whether this is their cause is not known.
- How the chipset link gets to Gen3 ([findings.md](findings.md)); the B565D4 port lists this as open.
- coreboot's rules (AGENTS.md): a person reads each patch before it is sent and signs it. No AI name in the commit message, and no AI replies to reviewers.

## Sources

- X370 port: https://review.coreboot.org/c/coreboot/+/77879 and https://hanetzer.github.io/Asrock-X370-Killer-Sli-AC-Coreboot/
- B450 Gaming Plus: https://gitlab.com/Scada04/coreboot-msi-ms7b86 ; Tomahawk and B565D4: https://github.com/Knogle/coreboot
- AM5: https://docs.dasharo.com/variants/msi_b850/releases/ and https://www.phoronix.com/review/msi-b850p-coreboot-opensil
- Vermeer patches: https://review.coreboot.org/c/coreboot/+/98212
- Glitch: https://arxiv.org/abs/2108.04575 and the slides https://i.blackhat.com/EU-21/Wednesday/EU-21-Buhren-One-Glitch-to-Rule-them-All-Fault-Injection-Attacks-Against-AMDs-Secure-Processor.pdf
- openSIL plans: https://www.techpowerup.com/342415/amd-opensil-targets-zen-6-support-in-the-first-half-of-2027
- coreboot's rules for AI: https://github.com/coreboot/coreboot/blob/main/AGENTS.md
