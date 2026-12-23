/* SPDX-License-Identifier: GPL-2.0-only */

/*
 * Boot switch inside the stock Gigabyte BIOS of the B550 AORUS ELITE V2.
 *
 * The PSP unpacks the stock BIOS to DRAM and starts the boot processor (and later every
 * other thread) at the last 16 bytes of it, in real mode with a CS base of 0x09ff0000.
 * The stock jump there is redirected to this code, which sits in 0xff padding of the same
 * 64 KiB segment. Unless CMOS says otherwise it puts everything back and continues with
 * the stock code, so the stock BIOS boots as if nothing had changed.
 *
 * CMOS bank 1 (ports 0x72/0x73, battery backed):
 *   0xe3  0x5c, anything else means "stock"
 *   0xe4  mode, 0xe5 its complement:
 *           1  check the coreboot image in flash, note the result in 0xe7, boot stock
 *           2  start coreboot once
 *           3  start coreboot while 0xe6 (tries left, 1-3) is not used up
 *           4  boot stock once, then as mode 3
 *   0xe7  result, see RES_*
 * Modes 1 and 2 are cleared before anything else happens, and if the clearing does not
 * read back, stock boots. So the reset button always leads back to the stock BIOS.
 *
 * No memory is written before coreboot is started. ESP and EBP hold the EAX and EDX of the
 * reset; the first thing the stock code does is to copy them there as well.
 */

#include "hook.h"

/* Offset in the reset segment = link address, so CS relative addresses need no fixing */
#define LINEAR(x)	(HOOK_SEGMENT + (x))

.macro cmos_read idx
	movb	$\idx, %al
	outb	%al, $0x72
	inb	$0x73, %al
.endm

.macro cmos_write idx, val
	movb	$\idx, %al
	outb	%al, $0x72
	movb	\val, %al
	outb	%al, $0x73
.endm

.code16
.text
.globl hook_start
hook_start:
	cli
	movl	%eax, %esp
	movl	%edx, %ebp

	/* Only the boot processor may touch CMOS; the others arrive here all at once. */
	movl	$0x1b, %ecx
	rdmsr
	testb	$1, %ah
	jz	stock

	cmos_read CMOS_MAGIC
	cmpb	$HOOK_MAGIC, %al
	jne	stock
	cmos_read CMOS_MODE
	movb	%al, %bl
	cmos_read CMOS_MODE_INV
	xorb	%bl, %al
	incb	%al
	jnz	stock

	cmpb	$MODE_CHECK, %bl
	je	disarm
	cmpb	$MODE_ONCE, %bl
	je	disarm
	cmpb	$MODE_ALWAYS, %bl
	je	count
	cmpb	$MODE_STOCK_FIRST, %bl
	jne	stock
	cmos_write CMOS_MODE, $MODE_ALWAYS
	cmos_write CMOS_MODE_INV, $(0xff - MODE_ALWAYS)
	jmp	stock

disarm:
	cmos_write CMOS_MODE, $0
	cmos_write CMOS_MODE_INV, $0
	cmos_read CMOS_MODE
	testb	%al, %al
	jnz	stock
	cmos_read CMOS_MODE_INV
	testb	%al, %al
	jnz	stock
	jmp	armed

count:
	cmos_read CMOS_TRIES
	decb	%al
	cmpb	$MAX_TRIES, %al
	jae	stock
	movb	%al, %bh
	cmos_write CMOS_TRIES, %bh
	cmos_read CMOS_TRIES
	cmpb	%bh, %al
	jne	stock

	/*
	 * Protected mode with the reset CS still cached: 32-bit addresses through DS, and the
	 * way back to the stock code does not have to rebuild the CS base.
	 */
armed:
	lgdtl	%cs:gdt_pointer
	movl	%cr0, %eax
	orb	$1, %al
	movl	%eax, %cr0
	jmp	1f
1:	movw	$(flat_data - gdt), %ax
	movw	%ax, %ds

	/* Header: magic, plausible addresses, and 16 words that add up to zero */
	movb	$RES_BAD_HEADER, %bh
	movl	$HEADER_ADDR, %esi
	xorl	%eax, %eax
	movw	$16, %cx
1:	addl	(%esi), %eax
	addl	$4, %esi
	decw	%cx
	jnz	1b
	testl	%eax, %eax
	jnz	give_up
	movl	$HEADER_ADDR, %esi
	cmpl	$HEADER_MAGIC0, (%esi)
	jne	give_up
	cmpl	$HEADER_MAGIC1, 4(%esi)
	jne	give_up
	movl	H_LEN(%esi), %ecx
	leal	-4(%ecx), %eax
	cmpl	$(MAX_LEN - 4), %eax
	ja	give_up
	testb	$3, %cl
	jnz	give_up
	movl	H_DST(%esi), %edi
	cmpl	$DST_MIN, %edi
	jb	give_up
	addl	%ecx, %edi
	cmpl	$DST_MAX, %edi
	ja	give_up
	testw	%di, %di		/* has to end on a 64 KiB boundary, like any reset segment */
	jnz	give_up
	movl	H_SRC(%esi), %edi
	cmpl	$HEADER_ADDR, %edi
	jbe	give_up
	addl	%ecx, %edi
	jc	give_up

	/* Checksum of the image in flash */
	incb	%bh			/* RES_BAD_IMAGE */
	movl	H_SRC(%esi), %edi
	shrl	$2, %ecx
	xorl	%eax, %eax
1:	roll	$1, %eax
	addl	(%edi), %eax
	addl	$4, %edi
	decl	%ecx
	jnz	1b
	cmpl	H_SUM(%esi), %eax
	jne	give_up
	incb	%bh			/* RES_GOOD */
	cmpb	$MODE_CHECK, %bl
	je	give_up

	/* Copy it, and check what arrived in DRAM */
	incb	%bh			/* RES_BAD_COPY */
	movl	H_LEN(%esi), %ecx
	shrl	$2, %ecx
	movl	H_DST(%esi), %edi
	movl	H_SRC(%esi), %esi
1:	movl	(%esi), %eax
	movl	%eax, (%edi)
	addl	$4, %esi
	addl	$4, %edi
	decl	%ecx
	jnz	1b
	movl	$HEADER_ADDR, %esi
	movl	H_LEN(%esi), %ecx
	shrl	$2, %ecx
	movl	H_DST(%esi), %edi
	xorl	%eax, %eax
1:	roll	$1, %eax
	addl	(%edi), %eax
	addl	$4, %edi
	decl	%ecx
	jnz	1b
	cmpl	H_SUM(%esi), %eax
	jne	give_up

	/*
	 * Start coreboot at its own reset vector. Its code expects CS to be 0xf000 with the
	 * base of its last 64 KiB, exactly what the PSP sets up. In protected mode a
	 * descriptor can have that number and base; coreboot's first instructions work the
	 * same with protected mode already on.
	 */
	subl	$0x10000, %edi		/* EDI = end of the image */
	movl	%edi, %eax
	shll	$16, %eax
	movw	$0xffff, %ax
	addr32 movl %eax, LINEAR(start_code)
	movl	%edi, %eax
	andl	$0xff000000, %eax
	shrl	$16, %edi
	andl	$0xff, %edi
	orl	%edi, %eax
	orl	$0x00009b00, %eax
	addr32 movl %eax, LINEAR(start_code) + 4
	cmos_write CMOS_RESULT, $RES_STARTED
	movw	$(small_data - gdt), %ax
	movw	%ax, %ds
	lgdtl	%cs:start_gdt_pointer
	movl	%esp, %eax
	movl	%ebp, %edx
	xorl	%ebx, %ebx
	xorl	%ecx, %ecx
	xorl	%esi, %esi
	xorl	%edi, %edi
	ljmpw	$0xf000, $0xfff0

	/* Note the result and continue with stock, in the state the CPU had at reset */
give_up:
	cmos_write CMOS_RESULT, %bh
	movw	$(small_data - gdt), %ax
	movw	%ax, %ds
	movl	%cr0, %eax
	andb	$0xfe, %al
	movl	%eax, %cr0
	jmp	1f
1:	xorw	%ax, %ax
	movw	%ax, %ds
	lgdtl	%cs:reset_gdt_pointer
	xorl	%esi, %esi
	xorl	%edi, %edi
stock:
	xorl	%ebx, %ebx
	xorl	%ecx, %ecx
	movl	%esp, %eax
	movl	%ebp, %edx
	xorl	%esp, %esp
	xorl	%ebp, %ebp
	jmp	STOCK_ENTRY

	.balign	16
gdt:
	.quad	0
flat_data:				/* 4 GiB from 0 */
	.word	0xffff, 0
	.byte	0, 0x93, 0xcf, 0
small_data:				/* 64 KiB from 0, as after a reset */
	.word	0xffff, 0
	.byte	0, 0x93, 0x00, 0
gdt_end:
start_code:				/* filled in above */
	.quad	0
gdt_pointer:
	.word	gdt_end - gdt - 1
	.long	LINEAR(gdt)
start_gdt_pointer:			/* selector 0xf000 is start_code */
	.word	0xf007
	.long	LINEAR(start_code) - 0xf000
reset_gdt_pointer:
	.word	0xffff
	.long	0
.globl hook_end
hook_end:
