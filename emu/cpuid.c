/* SPDX-License-Identifier: GPL-2.0-only */
void do_cpuid(unsigned a, unsigned c, unsigned *o){__asm__ volatile("cpuid":"=a"(o[0]),"=b"(o[1]),"=c"(o[2]),"=d"(o[3]):"a"(a),"c"(c));}
