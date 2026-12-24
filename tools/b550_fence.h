/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * LOCAL TEST BUILD for one board: Gigabyte B550 AORUS ELITE V2, MX25U25643G behind the AMD SPI100 controller.
 * This binary can read the chip and can erase or program ONE 4 KiB block. Every other SPI opcode, and
 * every erase or program outside that block, is refused before it reaches the controller.
 * No status/config register write, no 4-byte mode switch, no extended address register.
 */
#ifndef B550_FENCE_H
#define B550_FENCE_H
#include <stdint.h>

#define B550_BLOCK_START 0x00c00000u
#define B550_BLOCK_END   0x00c01000u	/* exclusive */

/* cmd = opcode, a = the bytes after the opcode, n = their count. 0 = allowed, else the reason. */
static inline int b550_fence(uint8_t cmd, const uint8_t *a, unsigned int n)
{
	uint32_t addr, len;

	switch (cmd) {
	case 0x9f: case 0x5a: case 0x05: case 0x15: case 0x2b: case 0x13:
		return 0;	/* RDID, SFDP, RDSR, RDCR, RDSCUR, READ with 4-byte address */
	case 0x06: case 0x04:
		return n == 0 ? 0 : 2;	/* WREN, WRDI */
	case 0x21:	/* 4 KiB sector erase, 4-byte address */
		if (n != 4)
			return 2;
		addr = (uint32_t)a[0] << 24 | (uint32_t)a[1] << 16 | (uint32_t)a[2] << 8 | a[3];
		return addr == B550_BLOCK_START ? 0 : 3;
	case 0x12:	/* page program, 4-byte address */
		if (n < 5 || n > 4 + 256)
			return 2;
		addr = (uint32_t)a[0] << 24 | (uint32_t)a[1] << 16 | (uint32_t)a[2] << 8 | a[3];
		len = n - 4;
		if (addr < B550_BLOCK_START || addr >= B550_BLOCK_END || len > B550_BLOCK_END - addr)
			return 3;
		if ((addr & 0xff) + len > 0x100)
			return 4;	/* would wrap around inside the page */
		return 0;
	default:
		return 1;
	}
}
#endif
