/* SPDX-License-Identifier: GPL-2.0-only */
/* Unit test of tools/b550_fence.h, the filter built into tools/bin/flashrom-testblock. */
#include <stdio.h>
#include <string.h>
#include "../tools/b550_fence.h"
static int bad;
static void t(const char *name, int want_allowed, uint8_t cmd, uint32_t addr, unsigned int data)
{
	uint8_t a[4 + 300]; unsigned int n = 0;
	memset(a, 0xa5, sizeof(a));
	if (addr != 0xffffffffu) { a[0] = addr >> 24; a[1] = addr >> 16; a[2] = addr >> 8; a[3] = addr; n = 4 + data; }
	int allowed = b550_fence(cmd, a, n) == 0;
	if (allowed != want_allowed) { printf("FAIL  %s\n", name); bad = 1; }
}
#define NOADDR 0xffffffffu
int main(void)
{
	unsigned int op, i;
	/* every opcode with no bytes: only the reads, WREN and WRDI may pass */
	for (op = 0; op < 256; op++) {
		int ok = op == 0x9f || op == 0x5a || op == 0x05 || op == 0x15 || op == 0x2b || op == 0x13 || op == 0x06 || op == 0x04;
		t("opcode table", ok, op, NOADDR, 0);
	}
	/* every opcode with an address inside the block and data: only read, erase-less program may pass */
	for (op = 0; op < 256; op++) {
		int ok = op == 0x9f || op == 0x5a || op == 0x05 || op == 0x15 || op == 0x2b || op == 0x13 || op == 0x12;
		t("opcode table with address", ok, op, 0x00c00000, 16);
	}
	t("erase of the block", 1, 0x21, 0x00c00000, 0);
	t("erase inside the block, not at its start", 0, 0x21, 0x00c00800, 0);
	t("erase of the block before", 0, 0x21, 0x00bff000, 0);
	t("erase of the block after", 0, 0x21, 0x00c01000, 0);
	t("erase of block 0", 0, 0x21, 0x00000000, 0);
	t("erase in the upper bank", 0, 0x21, 0x01c00000, 0);
	t("erase with trailing bytes", 0, 0x21, 0x00c00000, 1);
	t("3-byte erase 0x20", 0, 0x20, 0x00c00000, 0);
	t("64 KiB erase 0xdc", 0, 0xdc, 0x00c00000, 0);
	t("64 KiB erase 0xd8", 0, 0xd8, 0x00c00000, 0);
	t("32 KiB erase 0x5c", 0, 0x5c, 0x00c00000, 0);
	t("chip erase 0x60", 0, 0x60, NOADDR, 0);
	t("chip erase 0xc7", 0, 0xc7, NOADDR, 0);
	t("status register write 0x01", 0, 0x01, NOADDR, 0);
	t("enter 4-byte mode 0xb7", 0, 0xb7, NOADDR, 0);
	t("exit 4-byte mode 0xe9", 0, 0xe9, NOADDR, 0);
	t("extended address register 0xc5", 0, 0xc5, NOADDR, 0);
	t("reset 0x66", 0, 0x66, NOADDR, 0);
	t("reset 0x99", 0, 0x99, NOADDR, 0);
	t("3-byte program 0x02", 0, 0x02, 0x00c00000, 16);
	t("program first page", 1, 0x12, 0x00c00000, 256);
	t("program last 64 bytes", 1, 0x12, 0x00c00fc0, 64);
	t("program last byte", 1, 0x12, 0x00c00fff, 1);
	t("program one byte past the end", 0, 0x12, 0x00c00fc0, 65);
	t("program just before the block", 0, 0x12, 0x00bfffff, 1);
	t("program just after the block", 0, 0x12, 0x00c01000, 1);
	t("program with no data", 0, 0x12, 0x00c00000, 0);
	t("program wrapping in its page", 0, 0x12, 0x00c00080, 200);
	t("program more than a page", 0, 0x12, 0x00c00000, 257);
	t("program in the upper bank", 0, 0x12, 0x01c00000, 16);
	t("program at address 0", 0, 0x12, 0x00000000, 16);
	for (i = 0; i < 4096; i += 64)
		t("the 64 programs flashrom sends", 1, 0x12, 0x00c00000 + i, 64);
	t("read anywhere", 1, 0x13, 0x01ffffc0, 0);
	t("WREN with trailing bytes", 0, 0x06, 0x00c00000, 0);
	puts(bad ? "SOME FAILED" : "fence: all cases pass");
	return bad;
}
