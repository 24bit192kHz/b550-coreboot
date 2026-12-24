/* SPDX-License-Identifier: GPL-2.0-only */
/* Unit test of tools/b550_dual_fence.h: every opcode, and every 4 KiB block and page of 64 MiB. */
#include <stdio.h>
#include <string.h>
#include "../tools/b550_dual_fence.h"
static int bad;
static int allowed(uint8_t cmd, uint32_t addr, unsigned int data)
{
	uint8_t a[4 + 300]; memset(a, 0xa5, sizeof a);
	a[0] = addr >> 24; a[1] = addr >> 16; a[2] = addr >> 8; a[3] = addr;
	return b550_fence(cmd, a, 4 + data) == 0;
}
static void t(const char *n, int got, int want) { if (got != want) { printf("FAIL  %s\n", n); bad = 1; } }
/* the areas once more, written down independently of the header */
static int mine(uint32_t b)
{
	if (b >= 0xa10 && b <= 0xa8f) return 1;
	if (b >= 0x1f10 && b <= 0x1fff) return 1;
#ifdef B550_INSTALL
	if (b >= 0x1e42 && b <= 0x1f0f) return 1;
	return b == 0x1279 || b == 0x1389 || b == 0x1489 || b == 0x16d1 || b == 0x1861 || b == 0x19e1;
#endif
	return 0;
}
int main(void)
{
	unsigned int erase = 0;
	for (unsigned int op = 0; op < 256; op++) {
		int rd = op == 0x9f || op == 0x5a || op == 0x05 || op == 0x15 || op == 0x2b || op == 0x13;
		t("opcode without bytes", b550_fence(op, (const uint8_t *)"", 0) == 0, rd || op == 0x06 || op == 0x04);
		t("opcode with address and data", allowed(op, 0x1f20000, 16), rd || op == 0x12);
		t("opcode with address only", allowed(op, 0x1f20000, 0), rd || op == 0x21);
	}
	for (uint32_t b = 0; b < 0x4000; b++) {
		uint32_t a = b << 12;
		t("erase of a block", allowed(0x21, a, 0), mine(b)); erase += allowed(0x21, a, 0);
		t("erase not at a block start", allowed(0x21, a + 0x800, 0), 0);
		t("3-byte erase", allowed(0x20, a, 0) || allowed(0xd8, a, 0) || allowed(0xdc, a, 0) || allowed(0x52, a, 0) || allowed(0x5c, a, 0), 0);
		t("program first page", allowed(0x12, a, 256), mine(b));
		t("program last byte", allowed(0x12, a + 0xfff, 1), mine(b));
		t("program past the page", allowed(0x12, a + 0xfff, 2), 0);
		t("program more than a page", allowed(0x12, a, 257), 0);
	}
	t("address above 32 MiB", allowed(0x21, 0x81f10000u, 0) || allowed(0x12, 0x03f10000u, 4) || allowed(0x21, 0xfff10000u, 0), 0);
	printf("%s: %u blocks of 8192 can be erased, %s\n", bad ? "SOME FAILED" : "fence: all cases pass", erase,
#ifdef B550_INSTALL
	       "install build"
#else
	       "coreboot build"
#endif
	);
	return bad;
}
