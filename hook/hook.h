/* SPDX-License-Identifier: GPL-2.0-only */

/* Shared by hook.S, the coreboot board code, tools/make_dual.py and tools/b550-boot. */

#ifndef B550_HOOK_H
#define B550_HOOK_H

/* Where the stock BIOS runs. Taken from its BIOS directory entry 0x62 and its reset vector. */
#define HOOK_SEGMENT	0x09ff0000
#define HOOK_OFFSET	0xa000		/* free: 0x0000-0xafff of the segment is 0xff padding */
#define STOCK_ENTRY	0xe878

#define CMOS_MAGIC	0xe3
#define CMOS_MODE	0xe4
#define CMOS_MODE_INV	0xe5
#define CMOS_TRIES	0xe6
#define CMOS_RESULT	0xe7

#define HOOK_MAGIC	0x5c
#define MODE_CHECK	1
#define MODE_ONCE	2
#define MODE_ALWAYS	3
#define MODE_STOCK_FIRST 4
#define MAX_TRIES	3

#define RES_BAD_HEADER	0xa1
#define RES_BAD_IMAGE	0xa2
#define RES_GOOD	0xa3
#define RES_BAD_COPY	0xa4
#define RES_STARTED	0xa5

/* Upper flash bank as the CPU sees it; 64 KiB erase block of its own, away from the hook */
#define HEADER_ADDR	0xfff10000
#define HEADER_MAGIC0	0x30353542	/* "B550" */
#define HEADER_MAGIC1	0x31304243	/* "CB01" */
#define H_SRC		8
#define H_DST		12
#define H_LEN		16
#define H_SUM		20		/* sum = rol(sum, 1) + word, over the image */

/* The stock image ends at 0x0a000000 and the memory training data starts at 0x0a200000. */
#define DST_MIN		0x0a240000
#define DST_MAX		0x0b000000
#define MAX_LEN		0x20000

#endif
