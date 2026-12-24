/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * LOCAL BUILDS for one board: Gigabyte B550 AORUS ELITE V2, MX25U25643G behind the AMD SPI100 controller.
 * They can read the chip, and erase or program only the areas listed here. Every other SPI opcode, and
 * every erase or program outside those areas, is refused before it reaches the controller.
 * No status/config register write, no 4-byte mode switch, no extended address register.
 *
 *   flashrom-cb       (default)         coreboot's own area and its log. Nothing the stock BIOS needs.
 *   flashrom-install  (-DB550_INSTALL)  also the stock boot image, the free end of the chip, and the six
 *                                       BIOS directory blocks. Used by tools/b550_flash.py install/uninstall.
 */
#ifndef B550_FENCE_H
#define B550_FENCE_H
#include <stdint.h>

/* 4 KiB aligned, end exclusive */
static const struct { uint32_t start, end; } b550_area[] = {
	{ 0x00a10000u, 0x00a90000u },	/* coreboot's log */
	{ 0x01f10000u, 0x02000000u },	/* coreboot */
#ifdef B550_INSTALL
	{ 0x01e42000u, 0x01f10000u },	/* the image the PSP loads (0x62), and 8 KiB free behind it */
	{ 0x01279000u, 0x0127a000u }, { 0x016d1000u, 0x016d2000u },	/* BIOS directories: $BHD and $BL2 of each CPU family */
	{ 0x01389000u, 0x0138a000u }, { 0x01861000u, 0x01862000u },
	{ 0x01489000u, 0x0148a000u }, { 0x019e1000u, 0x019e2000u },
#endif
};

/* cmd = opcode, a = the bytes after the opcode, n = their count. 0 = allowed, else the reason. */
static inline int b550_fence(uint8_t cmd, const uint8_t *a, unsigned int n)
{
	uint32_t addr, len;
	unsigned int i;

	switch (cmd) {
	case 0x9f: case 0x5a: case 0x05: case 0x15: case 0x2b: case 0x13:
		return 0;	/* RDID, SFDP, RDSR, RDCR, RDSCUR, READ with 4-byte address */
	case 0x06: case 0x04:
		return n == 0 ? 0 : 2;	/* WREN, WRDI */
	case 0x21:	/* 4 KiB sector erase, 4-byte address */
		if (n != 4)
			return 2;
		len = 4096;
		break;
	case 0x12:	/* page program, 4-byte address */
		if (n < 5 || n > 4 + 256)
			return 2;
		len = n - 4;
		if (a[3] + len > 0x100)
			return 4;	/* would wrap around inside the page */
		break;
	default:
		return 1;
	}
	addr = (uint32_t)a[0] << 24 | (uint32_t)a[1] << 16 | (uint32_t)a[2] << 8 | a[3];
	if (cmd == 0x21 && addr & 0xfff)
		return 3;
	for (i = 0; i < sizeof(b550_area) / sizeof(b550_area[0]); i++)
		if (addr >= b550_area[i].start && addr < b550_area[i].end && len <= b550_area[i].end - addr)
			return 0;
	return 3;
}
#endif
