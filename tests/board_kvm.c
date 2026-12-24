/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Go on from the moment our coreboot jumps to its payload, on 32 real CPU threads through KVM.
 *
 *   board_kvm HANDOFF-DIR DISK [seconds=N] [cpus=N] [smi=real|model] [trace=FILE] [cmos=FILE]
 *
 * emu/emu.py --handoff DIR boots the image for this board and saves the RAM, the PCI devices as
 * coreboot set them up, the chipset registers, the CMOS and every thread's MSRs. This program
 * loads them and lets the payload, a boot loader and Linux run on them: the memory map, ACPI and
 * SMBIOS tables, PCI windows, thread start, MSRs and (smi=real) the SMM handler are coreboot's own.
 *
 * Working device models: interrupt controllers and PIT (KVM), HPET, PM timer, CMOS/RTC, both NVMe
 * controllers (the first one holds DISK, read-only for the file), idle xHCI and AHCI controllers,
 * the IOMMU's command queue, and one serial port at 0x3f8 that the real board does not have.
 * The rest of the PCI devices have their config space and memory that remembers what is written.
 * Exit code 0: the guest switched itself off.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/kvm.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <cpuid.h>

typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
#define TOM 0xc0000000ull
#define G4 0x100000000ull
#define NCPU 32

static int kvm, vm, vcpu[NCPU], ncpu = NCPU, realsmi;
static struct kvm_run *runs[NCPU];
static u8 *ram, *high, *rom, *disk; static u64 tom2, disklen;
static pthread_mutex_t big = PTHREAD_MUTEX_INITIALIZER;
static FILE *tr; static volatile int finished; static int code = 1;
static u64 nexit[NCPU];

static void die(const char *s) { perror(s); _exit(2); }
static int ck(int r, const char *n) { if (r < 0) die(n); return r; }
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
static double t0;
static void note(const char *f, ...) __attribute__((format(printf, 1, 2)));
#include <stdarg.h>
static void note(const char *f, ...)
{
	va_list a; va_start(a, f); fprintf(tr, "%8.3f ", now() - t0); vfprintf(tr, f, a); fputc('\n', tr); va_end(a);
}
static void finish(const char *why, int c)
{
	if (finished) return;
	fflush(stdout); printf("\n[board_kvm] %s after %.1f s\n", why, now() - t0); fflush(stdout);
	code = c; finished = 1;
}
static void *gpa(u64 a, u64 n)
{
	if (a + n <= TOM) return ram + a;
	if (a >= G4 && a + n <= tom2) return high + (a - G4);
	return 0;
}

/* ------------------------------------------------------------------ PCI */
struct dev { u8 bus, dv, fn, bridge, c[4096]; struct { u64 size; u32 fl; } bar[13]; u8 *mem[13]; int nvme; } devs[96];
static int ndev;
static struct dev *find(int b, int d, int f) { for (int i = 0; i < ndev; i++) if (devs[i].bus == b && devs[i].dv == d && devs[i].fn == f) return &devs[i]; return 0; }
static u32 r32(struct dev *d, int o) { u32 v; memcpy(&v, d->c + o, 4); return v; }
static u64 barbase(struct dev *d, int i)
{
	u64 b = r32(d, 0x10 + 4 * i) & (i == 8 ? ~0x7ffu : ~0xfu);
	if (d->bar[i].fl & 4) b |= (u64)r32(d, 0x14 + 4 * i) << 32;
	return b;
}
static u32 smnidx[2];
static u32 cpc[NCPU][4];	/* what the SMU knows of each thread: highest, nominal, nonlinear, lowest */
static u64 pcc; static int npcc[2];		/* shared memory of the CPPC mailbox, if coreboot opened it; commands: read, write */
static u64 cfg_rd(int b, int dv, int f, int o, int n)
{
	struct dev *d = find(b, dv, f); u64 v = 0;
	if (!d) return ~0ull;
	if (!b && !dv && !f && ((o & ~3) == 0x64 || (o & ~3) == 0xbc)) { note("smn read %x", smnidx[(o & ~3) == 0xbc]); return 0; }
	memcpy(&v, d->c + o, n); return v;
}
static void cfg_wr(int b, int dv, int f, int o, int n, u64 v)
{
	struct dev *d = find(b, dv, f);
	if (!d) return;
	if (!b && !dv && !f && (o == 0x60 || o == 0xb8)) { smnidx[o == 0xb8] = v; return; }
	if (!b && !dv && !f && (o == 0x64 || o == 0xbc)) { note("SMN WRITE %x = %llx", smnidx[o == 0xbc], (unsigned long long)v); return; }
	for (int i = 0; i < n; i++) {
		int a = o + i, k = (a & ~3) - 0x10 >> 2; u8 x = v >> 8 * i;
		if (a < 4 || a == 6 || a == 7 || (a >= 8 && a < 0xc) || a == 0xe || a == 0x34 || (a >= 0x2c && a < 0x30 && !d->bridge)) continue;
		if (a >= 0x10 && (a < (d->bridge ? 0x18 : 0x28) || (a & ~3) == (d->bridge ? 0x38 : 0x30))) {
			int hi = k > 0 && !d->bar[k].size && d->bar[k-1].size && d->bar[k-1].fl & 4;
			u64 m = hi ? ~(d->bar[k-1].size - 1) >> 32 : d->bar[k].size ? ~(d->bar[k].size - 1) : 0;
			x &= m >> 8 * (a & 3); if (!(a & 3) && !hi) x |= d->bar[k].fl;
			if ((a & ~3) == 0x30 && !(a & 3)) x |= v >> 8 * i & 1;
		}
		d->c[a] = x;
	}
	if (o < 0x40) note("cfg %02x:%02x.%x +%x/%d = %llx", b, dv, f, o, n, (unsigned long long)v);
}

/* ------------------------------------------------------------------ NVMe */
struct q { u64 base; u32 size, head, tail; int cq, phase, ien, vec, used; };
struct nvme { struct dev *d; u32 cc, csts, aqa, intm; u64 asq, acq; struct q sq[40], cq[40]; u8 *img; u64 blocks; int tbl, tbar, pend[64], ncmd; } nv[2];
static void msix(struct nvme *c, int v)
{
	struct dev *d = c->d; int cap = d->c[0x34];
	for (; cap; cap = d->c[cap + 1]) {
		if (d->c[cap] == 0x11 && d->c[cap + 3] & 0x80) {
			u32 *e = (u32 *)(d->mem[c->tbar] + c->tbl + 16 * v);
			if (e[3] & 1 || d->c[cap + 3] & 0x40) { c->pend[v] = 1; return; }
			struct kvm_msi m = { .address_lo = e[0], .address_hi = e[1], .data = e[2] };
			c->pend[v] = 0; ck(ioctl(vm, KVM_SIGNAL_MSI, &m), "msi"); return;
		}
		if (d->c[cap] == 5 && d->c[cap + 2] & 1) {
			int l = d->c[cap + 2] & 0x80 ? 4 : 0; struct kvm_msi m = { .address_lo = r32(d, cap + 4), .address_hi = l ? r32(d, cap + 8) : 0, .data = d->c[cap + 8 + l] | d->c[cap + 9 + l] << 8 };
			ck(ioctl(vm, KVM_SIGNAL_MSI, &m), "msi"); return;
		}
	}
}
static int xfer(struct nvme *c, u32 *s, u8 *buf, u64 n, int in)
{
	u64 p1 = *(u64 *)(s + 6), p2 = *(u64 *)(s + 8), k = 4096 - (p1 & 4095), *l = 0; int li = 0;
	if (k > n) k = n;
	void *g = gpa(p1, k); if (!g) return 1;
	in ? memcpy(g, buf, k) : memcpy(buf, g, k); buf += k; n -= k;
	if (n > 4096) { l = gpa(p2, 8); li = 0; if (!l) return 1; }
	while (n) {
		u64 a = p2;
		if (l) { if ((((uintptr_t)(l + li)) & 4095) == 4088 && n > 4096) { l = gpa(l[li], 8); li = 0; if (!l) return 1; } a = l[li++]; }
		k = n > 4096 ? 4096 : n; if (!(g = gpa(a, k))) return 1;
		in ? memcpy(g, buf, k) : memcpy(buf, g, k); buf += k; n -= k;
	}
	return 0;
}
static void complete(struct nvme *c, int sq, u16 cid, u16 st, u32 res)
{
	struct q *q = &c->cq[c->sq[sq].cq]; u32 *e = gpa(q->base + 16 * q->tail, 16);
	if (!e) { note("NVMe: completion queue outside memory"); return; }
	e[0] = res; e[1] = 0; e[2] = c->sq[sq].head | sq << 16; __sync_synchronize();
	e[3] = cid | (u32)(st << 1 | q->phase) << 16;
	if (++q->tail == q->size) { q->tail = 0; q->phase ^= 1; }
	if (q->ien) msix(c, q->vec);
}
static void command(struct nvme *c, int sq, u32 *s)
{
	static u8 b[4 << 20]; u8 op = s[0]; u16 cid = s[0] >> 16, st = 0; u32 res = 0; c->ncmd++;
	if (sq) {
		u64 lba = *(u64 *)(s + 10); u32 n = (s[12] & 0xffff) + 1;
		if (op == 1 || op == 2) {
			if (lba + n > c->blocks) st = 0x80;
			else if (xfer(c, s, c->img + lba * 512, n * 512ull, op == 2)) { st = 4; note("NVMe: DMA outside memory"); }
		} else if (op != 0 && op != 8 && op != 9) st = 1;
	} else switch (op) {
	case 6: memset(b, 0, 4096);
		if ((s[10] & 0xff) == 1) {
			*(u16 *)b = 0x144d; *(u16 *)(b + 2) = 0x144d; memset(b + 4, ' ', 68); memcpy(b + 4, "TEST", 4); memcpy(b + 24, "board_kvm disk", 14); memcpy(b + 64, "1", 1);
			b[77] = 5; *(u32 *)(b + 80) = 0x10300; *(u16 *)(b + 256) = 0; b[258] = 3; b[259] = 3; b[512] = 0x66; b[513] = 0x44; *(u32 *)(b + 516) = 1; b[525] = 0;
			strcpy((char *)b + 768, c == nv ? "nqn.2014-08.test:a" : "nqn.2014-08.test:b"); *(u16 *)(b + 78) = c - nv;
		} else if ((s[10] & 0xff) == 0) { *(u64 *)b = *(u64 *)(b + 8) = *(u64 *)(b + 16) = c->blocks; b[130] = 9; }
		else if ((s[10] & 0xff) == 2) { if (s[1] < 1) *(u32 *)b = 1; }
		else if ((s[10] & 0xff) == 3) { b[0] = 1; b[1] = 8; memset(b + 4, 0x11 + (c - nv), 8); }
		else st = 2;
		if (!st && xfer(c, s, b, 4096, 1)) st = 4;
		break;
	case 5: { int q = s[10] & 0xffff; if (q > 39) { st = 0x101; break; } c->cq[q] = (struct q){ .base = *(u64 *)(s + 6), .size = (s[10] >> 16) + 1, .phase = 1, .ien = s[11] >> 1 & 1, .vec = s[11] >> 16, .used = 1 }; break; }
	case 1: { int q = s[10] & 0xffff; if (q > 39) { st = 0x101; break; } c->sq[q] = (struct q){ .base = *(u64 *)(s + 6), .size = (s[10] >> 16) + 1, .cq = s[11] >> 16, .used = 1 }; break; }
	case 0: c->sq[s[10] & 0xffff].used = 0; break;
	case 4: c->cq[s[10] & 0xffff].used = 0; break;
	case 9: case 0xa: if ((s[10] & 0xff) == 7) res = 0x00200020; break;
	case 2: { u32 n = ((s[10] >> 16 & 0xffff) + 1) * 4; memset(b, 0, n); if (xfer(c, s, b, n, 1)) st = 4; break; }
	case 8: res = 1; break;
	case 0xc: return;
	default: st = 1; }
	complete(c, sq, cid, st, res);
}
static u32 nvme_rd(struct nvme *c, u32 o)
{
	switch (o) {
	case 0: return 0x3c033fff; case 4: return 0x20; case 8: return 0x10300; case 0x14: return c->cc; case 0x1c: return c->csts;
	case 0x24: return c->aqa; case 0x28: return c->asq; case 0x2c: return c->asq >> 32; case 0x30: return c->acq; case 0x34: return c->acq >> 32;
	case 0xc: case 0x10: return c->intm; }
	return 0;
}
static void nvme_wr(struct nvme *c, u32 o, u32 v)
{
	switch (o) {
	case 0xc: c->intm |= v; break; case 0x10: c->intm &= ~v; break;
	case 0x24: c->aqa = v; break; case 0x28: c->asq = c->asq >> 32 << 32 | v; break; case 0x2c: c->asq = (u32)c->asq | (u64)v << 32; break;
	case 0x30: c->acq = c->acq >> 32 << 32 | v; break; case 0x34: c->acq = (u32)c->acq | (u64)v << 32; break;
	case 0x14:
		if (v & 1 && !(c->cc & 1)) {
			c->sq[0] = (struct q){ .base = c->asq, .size = (c->aqa & 0xfff) + 1, .used = 1 };
			c->cq[0] = (struct q){ .base = c->acq, .size = (c->aqa >> 16 & 0xfff) + 1, .phase = 1, .ien = 1, .used = 1 };
			c->csts = 1; note("NVMe %ld enabled, admin queues %llx %llx", c - nv, (unsigned long long)c->asq, (unsigned long long)c->acq);
		}
		if (!(v & 1)) c->csts = 0;
		if (v & 0xc000) c->csts = (c->csts & ~0xc) | 8;
		c->cc = v; break;
	default:
		if (o >= 0x1000 && o < 0x1000 + 40 * 8) {
			int q = (o - 0x1000) / 8;
			if ((o - 0x1000) / 4 & 1) { c->cq[q].head = v; return; }
			struct q *s = &c->sq[q]; if (!s->used || v >= s->size) { note("NVMe: bad doorbell %x %x", o, v); return; }
			while (s->head != v) {
				u32 *e = gpa(s->base + 64 * s->head, 64); if (!e) { note("NVMe: queue outside memory"); return; }
				u32 cmd[16]; memcpy(cmd, e, 64); if (++s->head == s->size) s->head = 0;
				command(c, q, cmd);
			}
		}
	}
}

/* ------------------------------------------------------------------ fixed devices */
static u8 fch[0x100000];			/* 0xfed00000 up: FCH, HPET apart */
static u8 cmos[256], cmos0[256], rtc[128], ci, bi; static u32 cf8; static u8 pmi, iri, irqs[256], ports[65536];
static u16 pm1en, pm1cnt; static u32 ioa2i, ioa2[64] = { 0 };
static u64 hcfg, hcnt0; static double hstart; static struct { u64 cfg, cmp, per; } ht[3];
static u64 hpet_now(void) { return hcfg & 1 ? hcnt0 + (u64)((now() - hstart) * 14318180.) : hcnt0; }
static void pulse(int g) { struct kvm_irq_level l = { .irq = g, .level = 1 }; ck(ioctl(vm, KVM_IRQ_LINE, &l), "irq"); l.level = 0; ck(ioctl(vm, KVM_IRQ_LINE, &l), "irq"); }
static void *hpet_thread(void *x)
{
	for (;;) {
		usleep(200); if (!(hcfg & 1)) continue;
		pthread_mutex_lock(&big);
		for (int i = 0; i < 3; i++) if (ht[i].cfg & 4 && ht[i].cmp && (int64_t)(hpet_now() - ht[i].cmp) >= 0) {
			if (ht[i].cfg & 8 && ht[i].per) { while ((int64_t)(hpet_now() - ht[i].cmp) >= 0) ht[i].cmp += ht[i].per; } else ht[i].cmp = 0;
			pulse(hcfg & 2 && i < 2 ? (i ? 8 : 0) : (int)(ht[i].cfg >> 9 & 31));
		}
		pthread_mutex_unlock(&big);
	}
	return x;
}
static u64 hpet_rd(u32 o)
{
	if (o == 0) return 0x0429b17f10228201ull; if (o == 0x10) return hcfg; if (o == 0xf0) return hpet_now();
	if (o >= 0x100 && o < 0x160) { int i = (o - 0x100) / 32; return (o & 31) == 0 ? ht[i].cfg | 0x30ull | 0x00c0000000000000ull : (o & 31) == 8 ? ht[i].cmp : 0; }
	return 0;
}
static void hpet_wr(u32 o, u64 v)
{
	if (o == 0x10) { if (v & 1 && !(hcfg & 1)) hstart = now(); if (!(v & 1) && hcfg & 1) hcnt0 = hpet_now(); hcfg = v & 3; }
	else if (o == 0xf0) { hcnt0 = v; hstart = now(); }
	else if (o >= 0x100 && o < 0x160) { int i = (o - 0x100) / 32; if ((o & 31) == 0) ht[i].cfg = v & 0x3f4e; else if ((o & 31) == 8) { ht[i].cmp = v; if (ht[i].cfg & 8) ht[i].per = (u32)v; } }
}
static u8 ier, lcr, thri;
static int smis; static volatile int smipend[NCPU]; static pthread_t th[NCPU]; static int smidone;
static u64 io_rd(u16 p, int n)
{
	time_t t; struct tm m;
	switch (p) {
	case 0x70: return ci; case 0x72: return bi; case 0x73: return cmos[bi];
	case 0x71: {
		t = time(0); gmtime_r(&t, &m); int x[10] = { m.tm_sec, 0, m.tm_min, 0, m.tm_hour, 0, m.tm_wday + 1, m.tm_mday, m.tm_mon + 1, m.tm_year % 100 };
#define BCD(v) ((v) / 10 << 4 | (v) % 10)
		if (ci < 10 && !(ci < 6 && ci & 1)) return BCD(x[ci]);
		if (ci == 0x32) return 0x20;
		return ci == 0xa ? ((now() - (long)now()) > 0.998 ? 0xa6 : 0x26) : ci == 0xb ? 2 : ci == 0xc ? 0 : ci == 0xd ? 0x80 : rtc[ci]; }
	case 0xcd6: return pmi; case 0xcd7: return fch[0x80300 + pmi]; case 0xc00: return iri; case 0xc01: return irqs[iri];
	case 0xcf8: return cf8;
	case 0x408: return (u32)(u64)((now() - t0) * 3579545.);
	case 0x400: return 0; case 0x402: return pm1en; case 0x404: return pm1cnt;
	case 0x3f8: return 0; case 0x3f9: return ier; case 0x3fa: if (thri) { thri = 0; return 0xc2; } return 0xc1; case 0x3fb: return lcr; case 0x3fc: return 0xb; case 0x3fd: return 0x60; case 0x3fe: return 0xb0; case 0x3ff: return ports[0x3ff];
	case 0x61: return ports[0x61]; case 0x64: return 0; case 0x60: return 0xff; case 0xb2: return ports[0xb2]; case 0xb3: return ports[0xb3]; case 0x92: return 2; case 0x80: return 0;
	}
	if (p >= 0xcfc && p < 0xd00) return cf8 >> 31 ? cfg_rd(cf8 >> 16 & 255, cf8 >> 11 & 31, cf8 >> 8 & 7, (cf8 & 0xfc) | (cf8 >> 16 & 0xf00) | (p & 3), n) : ~0ull;
	if (p >= 0x400 && p < 0x500) { u64 v = 0; memcpy(&v, ports + p, n); return v; }
	note("io read %x/%d", p, n); return ~0ull;
}
static void io_wr(int me, u16 p, int n, u32 v)
{
	switch (p) {
	case 0x70: ci = v & 0x7f; return; case 0x72: bi = v; return; case 0x71: rtc[ci] = v; return;
	case 0x73: note("cmos %02x = %02x", bi, v); cmos[bi] = v; return;
	case 0x80: note("post %02x", v); return;
	case 0xcd6: pmi = v; return; case 0xcd7: fch[0x80300 + pmi] = v; note("PM %x = %x", pmi, v); return; case 0xc00: iri = v; return; case 0xc01: irqs[iri] = v; return;
	case 0xcf8: if (n == 4) { cf8 = v; return; } break;
	case 0xcf9: note("cf9 = %x", v); if (v & 4) finish("guest reset the board through port 0xcf9", 3); return;
	case 0x3f8: if (!(lcr & 0x80)) { putchar(v); if (ier & 2) { thri = 1; pulse(4); } } return;
	case 0x3f9: if (!(lcr & 0x80)) { ier = v; if (v & 2) { thri = 1; pulse(4); } } return; case 0x3fb: lcr = v; return;
	case 0x402: pm1en = v; return;
	case 0x404: if (v & 0x2000) { static char b[60]; snprintf(b, 60, "guest entered sleep type %d", v >> 10 & 7); note("%s", b); finish(b, (v >> 10 & 7) == 5 || (v >> 10 & 7) == 7 ? 0 : 4); } if ((pm1cnt ^ v) & 1) note("SCI_EN -> %d", v & 1); pm1cnt = v; return;
	case 0xb2: ports[0xb2] = v; note("SMI command %02x", v); smis++;
		if (realsmi) { fch[0x80280 + 75 / 8] |= 1 << 75 % 8;	/* status of the command port, source 75 */ for (int c = 0; c < ncpu; c++) { smipend[c] = 1; if (c != me) pthread_kill(th[c], SIGUSR1); } } else if (v == 0xe1) pm1cnt |= 1; else if (v == 0x1e) pm1cnt &= ~1;
		return;
	case 0x20: case 0x21: case 0xa0: case 0xa1: return;
	}
	if (p >= 0xcfc && p < 0xd00) { if (cf8 >> 31) cfg_wr(cf8 >> 16 & 255, cf8 >> 11 & 31, cf8 >> 8 & 7, (cf8 & 0xfc) | (cf8 >> 16 & 0xf00) | (p & 3), n, v); return; }
	memcpy(ports + p, &v, n); note("io write %x/%d = %x", p, n, v);
}
static void iommu_wr(struct dev *d, u8 *m, u32 o)
{
	if (o != 0x2008) return;
	u64 base = *(u64 *)(m + 8) & 0xffffffffff000ull; u32 len = 16u << (m[8 + 7] & 15), *h = (u32 *)(m + 0x2000), t = *(u32 *)(m + 0x2008);
	while (*h != t) {
		u32 *c = gpa(base + *h, 16); if (!c) { note("IOMMU: command queue outside memory"); return; }
		if (c[1] >> 28 == 1 && c[0] & 1) { u64 *w = gpa(((u64)(c[1] & 0xfffff) << 32 | c[0]) & ~7ull, 8); if (w) *w = *(u64 *)(c + 2); }
		*h = (*h + 16) % len;
	}
	(void)d;
}
static u8 iommumem[0x80000] = { [0x30] = 0x5a, 0x4a, 0x29, 0x22, 0xef, 0x77, 0x8f, 0x05 }; static u64 iommubase;
static void mmio(u64 a, u8 *p, int n, int w)
{
	u64 v = 0; if (w) memcpy(&v, p, n); else memset(p, 0, 8);
	if (a >= 0xf8000000 && a < 0xfc000000) {
		u32 x = a - 0xf8000000;
		if (w) cfg_wr(x >> 20, x >> 15 & 31, x >> 12 & 7, x & 0xfff, n, v); else { v = cfg_rd(x >> 20, x >> 15 & 31, x >> 12 & 7, x & 0xfff, n); memcpy(p, &v, n); }
		return;
	}
	if (a >= 0xfed00000 && a < 0xfed00400) {
		u32 o = a & 0x3ff;
		if (w) { if (n == 4 && o & 4) hpet_wr(o & ~7, v << 32 | (u32)hpet_rd(o & ~7)); else hpet_wr(o, n == 4 && o != 0xf0 && (o & 31) != 8 ? (hpet_rd(o) >> 32 << 32 | v) : v); }
		else { v = hpet_rd(o & ~7) >> 8 * (o & 7); memcpy(p, &v, n); }
		return;
	}
	if (pcc && a >= 0xfd000000 && a < 0xfd100000) {			/* window of the SMU */
		if (w && a == 0xfd010540 && v & 1) {
			u8 *m = ram + pcc; const int write = m[4] & 1; npcc[write]++;
			for (int t = 0; !write && t < NCPU; t++) memcpy(m + 8 + 0x100 * t, cpc[t], sizeof(cpc[t]));
			m[6] = 1; m[7] = 0;
		}
		else if (a != 0xfd010540) note("SMU window %s %llx/%d %llx", w ? "write" : "read", (unsigned long long)a, n, (unsigned long long)v);
		return;
	}
	if (iommubase && a >= iommubase && a < iommubase + sizeof iommumem) {
		u32 o = a - iommubase; static u8 seen[0x10000];
		if (o < 0x10000 && !seen[o]) { seen[o] = 1; note("IOMMU %s %x %llx", w ? "write" : "read", o, (unsigned long long)v); }
		if (w) { memcpy(iommumem + o, p, n); iommu_wr(0, iommumem, o); } else memcpy(p, iommumem + o, n);
		return;
	}
	if (a >= 0xfed80000 && a < 0xfee00000) {
		if (a >= 0xfed80800 && a < 0xfed80810) {			/* the same registers as ports 0x400-0x40f */
			if (w) io_wr(0, 0x400 + (a & 15), n, v); else { v = io_rd(0x400 + (a & 15), n); memcpy(p, &v, n); }
			return;
		}
		if (w && a >= 0xfed80280 && a < 0xfed80294) { for (int i = 0; i < n; i++) fch[(a & 0xfffff) + i] &= ~p[i]; return; }	/* SMI status: write one to clear */
		if (!w && a == 0xfed80294) { int x = 0; for (int i = 0; i < 5; i++) if (*(u32 *)(fch + 0x80280 + 4 * i)) x |= 2 << i; fch[0x80294] = x; }	/* SMI pointer: which status words have a bit set */
		if (w) { memcpy(fch + (a & 0xfffff), p, n); note("FCH %llx/%d = %llx", (unsigned long long)a, n, (unsigned long long)v); } else memcpy(p, fch + (a & 0xfffff), n);
		return;
	}
	if ((a & ~0xffull) == 0xfec01000) {
		if ((a & 0xf0) == 0) { if (w) ioa2i = v; else memcpy(p, &ioa2i, n); }
		else if (w) ioa2[ioa2i & 63] = v; else { u32 x = ioa2i == 1 ? 0x001f8021 : ioa2i == 0 ? 0x21000000 : ioa2[ioa2i & 63]; memcpy(p, &x, 4); }
		return;
	}
	for (int i = 0; i < ndev; i++) for (int k = 0; k < 9; k++) {
		struct dev *d = &devs[i];
		if (!d->bar[k].size || d->bar[k].fl & 1 || !(d->c[4] & 2)) continue;
		u64 b = barbase(d, k); if (!b || a < b || a + n > b + d->bar[k].size) continue;
		u32 o = a - b;
		if (d->nvme && k == 0 && o < 0x2000) {
			struct nvme *c = &nv[d->nvme - 1];
			if (w) { nvme_wr(c, o, v); if (n == 8) nvme_wr(c, o + 4, v >> 32); } else { v = nvme_rd(c, o) | (n == 8 ? (u64)nvme_rd(c, o + 4) << 32 : 0); memcpy(p, &v, n); }
			return;
		}
		if (d->bar[k].size > 64 << 20) { if (!w) memset(p, 0, n); return; }
		if (!d->mem[k]) d->mem[k] = calloc(1, d->bar[k].size);
		u8 *m = d->mem[k];
		if (w) memcpy(m + o, p, n);
		if (d->c[0xb] == 0xc && d->c[0xa] == 3) {		/* xHCI: resets at once, no ports in use */
			*(u32 *)m = 0x01100020; *(u32 *)(m + 4) = 0x0a000820; *(u32 *)(m + 0x10) = 0; *(u32 *)(m + 0x14) = 0x2000; *(u32 *)(m + 0x18) = 0x3000; *(u32 *)(m + 0x28) = 1;
			if (m[0x20] & 2) memset(m + 0x20, 0, 0x40); *(u32 *)(m + 0x24) = !(m[0x20] & 1);
		}
		if (d->c[0xb] == 1 && d->c[0xa] == 6) { *(u32 *)m = 0x40341f07; m[4] &= ~1; m[7] |= 0x80; *(u32 *)(m + 0xc) = 0xff; *(u32 *)(m + 0x10) = 0x10301; }
		if (d->nvme && k == nv[d->nvme - 1].tbar && w) { struct nvme *c = &nv[d->nvme - 1]; int t = (int)(o - c->tbl) / 16; if (o >= (u32)c->tbl && t < 64 && c->pend[t]) msix(c, t); }
		if (!w) memcpy(p, m + o, n);
		return;
	}
	static u64 last; if ((a & ~0xfffull) != last) { last = a & ~0xfffull; note("mmio %s %llx/%d %llx: nobody there", w ? "write" : "read", (unsigned long long)a, n, (unsigned long long)v); }
	if (!w) memset(p, 0xff, 8);
}

/* ------------------------------------------------------------------ threads */
static struct { u32 i; u64 v; } ms[NCPU][1024]; static int nms[NCPU];
static u64 *msr(int c, u32 i, int add)
{
	for (int k = 0; k < nms[c]; k++) if (ms[c][k].i == i) return &ms[c][k].v;
	if (!add || nms[c] == 1024) return 0;
	ms[c][nms[c]].i = i; ms[c][nms[c]].v = 0; return &ms[c][nms[c]++].v;
}
static void kick(int s) { (void)s; }
static void *cpu_thread(void *x)
{
	int me = (intptr_t)x; struct kvm_run *r = runs[me]; char b[80];
	while (!finished) {
		if (smipend[me]) { smipend[me] = 0; ck(ioctl(vcpu[me], KVM_SMI, 0), "smi"); __sync_fetch_and_add(&smidone, 1); }
		if (ioctl(vcpu[me], KVM_RUN, 0) < 0) { if (errno == EINTR || errno == EAGAIN) continue; die("run"); }
		nexit[me]++;
		pthread_mutex_lock(&big);
		switch (r->exit_reason) {
		case KVM_EXIT_IO: { u8 *p = (u8 *)r + r->io.data_offset;
			for (u32 i = 0; i < r->io.count; i++, p += r->io.size) { u32 v = 0; if (r->io.direction) { memcpy(&v, p, r->io.size); io_wr(me, r->io.port, r->io.size, v); } else { v = io_rd(r->io.port, r->io.size); memcpy(p, &v, r->io.size); } } break; }
		case KVM_EXIT_MMIO: mmio(r->mmio.phys_addr, r->mmio.data, r->mmio.len, r->mmio.is_write); break;
		case KVM_EXIT_X86_RDMSR: { u64 *v = msr(me, r->msr.index, 0); r->msr.error = 0; r->msr.data = r->msr.index == 0xe7 || r->msr.index == 0xe8 ? __builtin_ia32_rdtsc() : v ? *v : 0; if (!v || me == 0) note("cpu %d rdmsr %x -> %llx%s", me, r->msr.index, r->msr.data, v ? "" : " (unknown)"); break; }
		case KVM_EXIT_X86_WRMSR: *msr(me, r->msr.index, 1) = r->msr.data; r->msr.error = 0; note("cpu %d wrmsr %x = %llx", me, r->msr.index, r->msr.data); break;
		case KVM_EXIT_SHUTDOWN: snprintf(b, 80, "TRIPLE FAULT on thread %d", me); finish(b, 5); break;
		case KVM_EXIT_SYSTEM_EVENT: finish("system event", 6); break;
		case KVM_EXIT_INTR: break;
		default: snprintf(b, 80, "thread %d: exit reason %d (%x)", me, r->exit_reason, r->internal.suberror); finish(b, 7); }
		pthread_mutex_unlock(&big);
	}
	return 0;
}

int main(int argc, char **argv)
{
	char l[9000], path[600]; int secs = 60; struct dev *d = 0; u64 reg[24] = { 0 }; static const char *rn[] = { "eip", "eax", "ebx", "ecx", "edx", "esi", "edi", "ebp", "esp", "eflags", "cr0", "cr3", "cr4", "cs", "ds", "ss", "gdtr", "idtr" }; u64 lim[2] = { 0 };
	const char *cf = 0; tr = fopen("/dev/null", "w"); t0 = now();
	if (argc < 3) { fprintf(stderr, "see the source\n"); return 2; }
	for (int i = 3; i < argc; i++) {
		if (!strncmp(argv[i], "seconds=", 8)) secs = atoi(argv[i] + 8); else if (!strncmp(argv[i], "cpus=", 5)) ncpu = atoi(argv[i] + 5);
		else if (!strcmp(argv[i], "smi=real")) realsmi = 1; else if (!strcmp(argv[i], "smi=model")) realsmi = 0;
		else if (!strncmp(argv[i], "trace=", 6)) tr = fopen(argv[i] + 6, "w"); else if (!strncmp(argv[i], "cmos=", 5)) cf = argv[i] + 5; else return 2;
	}
	snprintf(path, 600, "%s/state.txt", argv[1]); FILE *f = fopen(path, "r"); if (!f) die(path);
	while (fgets(l, sizeof l, f)) {
		char n[16]; unsigned a, b, c, e; unsigned long long x, y;
		if (sscanf(l, "reg %15s %llx %llx", n, &x, &y) >= 2) { for (int i = 0; i < 18; i++) if (!strcmp(n, rn[i])) { reg[i] = x; if (i >= 16) lim[i - 16] = y; } }
		else if (sscanf(l, "msr %u %x %llx", &a, &b, &x) == 3) *msr(a, b, 1) = x;
		else if (sscanf(l, "mm %x %x", &a, &b) == 2) fch[a & 0xfffff] = b;
		else if (sscanf(l, "pm %x %x", &a, &b) == 2) irqs[a & 255] = b;
		else if (sscanf(l, "pcc %x", &a) == 1 && a < TOM - 0x10000) pcc = a;
		else if (sscanf(l, "cpc %u", &a) == 1 && a < NCPU) sscanf(l, "cpc %*u %u %u %u %u", &cpc[a][0], &cpc[a][1], &cpc[a][2], &cpc[a][3]);
		else if (sscanf(l, "pci %x %x %x %u", &a, &b, &c, &e) == 4) { d = &devs[ndev++]; d->bus = a; d->dv = b; d->fn = c; d->bridge = e; char *h = strrchr(l, ' ') + 1; for (int i = 0; i < 4096; i++) { unsigned v; sscanf(h + 2 * i, "%2x", &v); d->c[i] = v; } }
		else if (sscanf(l, "bar %x %llx %x", &a, &x, &b) == 3) { d->bar[(a - 0x10) / 4].size = x; d->bar[(a - 0x10) / 4].fl = b; }
	}
	fclose(f);
	tom2 = *msr(0, 0xc001001d, 1);
	snprintf(path, 600, "%s/ram.bin", argv[1]); int fd = ck(open(path, O_RDONLY), path);
	ram = mmap(0, TOM, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_NORESERVE, fd, 0);
	high = mmap(0, tom2 - G4, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
	snprintf(path, 600, "%s/rom.bin", argv[1]); fd = ck(open(path, O_RDONLY), path); rom = mmap(0, 16 << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
	snprintf(path, 600, "%s/cmos.bin", argv[1]); fd = ck(open(cf ? cf : path, O_RDONLY), "cmos"); if (read(fd, cmos, 256) != 256) return 2; memcpy(cmos0, cmos, 256);
	fd = ck(open(argv[2], O_RDONLY), argv[2]); struct stat st; fstat(fd, &st); disklen = st.st_size; disk = mmap(0, disklen, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_NORESERVE, fd, 0);
	if (ram == MAP_FAILED || high == MAP_FAILED || rom == MAP_FAILED || disk == MAP_FAILED) die("mmap");
	for (int i = 0, k = 0; i < ndev; i++) if (devs[i].c[0xb] == 1 && devs[i].c[0xa] == 8 && k < 2) {
		struct nvme *c = &nv[k]; c->d = &devs[i]; devs[i].nvme = ++k; c->img = k == 1 ? disk : calloc(1, 64 << 20); c->blocks = k == 1 ? disklen / 512 : 131072;
		for (int cap = devs[i].c[0x34]; cap; cap = devs[i].c[cap + 1]) if (devs[i].c[cap] == 0x11) { c->tbar = r32(&devs[i], cap + 4) & 7; c->tbl = r32(&devs[i], cap + 4) & ~7; }
		if (!devs[i].mem[c->tbar]) devs[i].mem[c->tbar] = calloc(1, devs[i].bar[c->tbar].size);
	}
	d = find(0, 0, 2); if (d) { iommubase = (r32(d, 0x44) & ~0x3fffu); note("IOMMU at %llx, enabled bit %d", (unsigned long long)iommubase, r32(d, 0x44) & 1); }

	kvm = ck(open("/dev/kvm", O_RDWR), "/dev/kvm"); vm = ck(ioctl(kvm, KVM_CREATE_VM, 0ul), "vm");
	ck(ioctl(vm, KVM_SET_TSS_ADDR, 0xfeffc000ul), "tss"); ck(ioctl(vm, KVM_CREATE_IRQCHIP, 0), "irqchip");
	struct kvm_pit_config pit = { .flags = KVM_PIT_SPEAKER_DUMMY }; ck(ioctl(vm, KVM_CREATE_PIT2, &pit), "pit");
	struct { struct kvm_irq_routing h; struct kvm_irq_routing_entry e[64]; } *rt = calloc(1, sizeof *rt);	/* IRQ 0 arrives at I/O APIC pin 2, as on every PC */
	for (int i = 0; i < 24; i++) {
		if (i < 16 && i != 2) { struct kvm_irq_routing_entry *e = &rt->e[rt->h.nr++]; e->gsi = i; e->type = KVM_IRQ_ROUTING_IRQCHIP; e->u.irqchip.irqchip = i < 8 ? KVM_IRQCHIP_PIC_MASTER : KVM_IRQCHIP_PIC_SLAVE; e->u.irqchip.pin = i & 7; }
		if (i != 2) { struct kvm_irq_routing_entry *e = &rt->e[rt->h.nr++]; e->gsi = i; e->type = KVM_IRQ_ROUTING_IRQCHIP; e->u.irqchip.irqchip = KVM_IRQCHIP_IOAPIC; e->u.irqchip.pin = i ? i : 2; }
	}
	ck(ioctl(vm, KVM_SET_GSI_ROUTING, rt), "routing");
	for (int as = 0; as < (realsmi ? 2 : 1); as++) {
		struct kvm_userspace_memory_region m[] = { { as << 16 | 0, 0, 0, TOM, (uintptr_t)ram }, { as << 16 | 1, 0, G4, tom2 - G4, (uintptr_t)high }, { as << 16 | 2, KVM_MEM_READONLY, 0xff000000u, 16 << 20, (uintptr_t)rom } };
		for (int i = 0; i < 3; i++) ck(ioctl(vm, KVM_SET_USER_MEMORY_REGION, &m[i]), "memory");
		if (!as && realsmi) { struct kvm_enable_cap c = { .cap = KVM_CAP_X86_SMM }; if (ioctl(vm, KVM_ENABLE_CAP, &c) < 0) note("KVM_CAP_X86_SMM needs no enabling"); }
	}
	struct kvm_enable_cap cap = { .cap = KVM_CAP_X86_USER_SPACE_MSR, .args = { KVM_MSR_EXIT_REASON_UNKNOWN | KVM_MSR_EXIT_REASON_INVAL | KVM_MSR_EXIT_REASON_FILTER } };
	ck(ioctl(vm, KVM_ENABLE_CAP, &cap, 0), "msr exits");
	static u8 deny[0x20], deny8b[8];	/* bit 0: the access comes to us and gets coreboot's value */
	struct kvm_msr_filter mf = { .flags = KVM_MSR_FILTER_DEFAULT_ALLOW, .ranges = { { KVM_MSR_FILTER_READ | KVM_MSR_FILTER_WRITE, 0x100, 0xc0010000, deny }, { KVM_MSR_FILTER_READ, 8, 0x8b, deny8b } } };
	memset(deny, 0xff, sizeof deny);
	for (u32 i = 0x10; i < 0x100; i++) deny[i / 8] &= ~(1 << (i % 8));
	ck(ioctl(vm, KVM_X86_SET_MSR_FILTER, &mf), "msr filter");
	struct kvm_enable_cap mw = { .cap = KVM_CAP_X86_DISABLE_EXITS, .args = { KVM_X86_DISABLE_EXITS_MWAIT } };
	int mwait = ioctl(kvm, KVM_CHECK_EXTENSION, KVM_CAP_X86_DISABLE_EXITS) & KVM_X86_DISABLE_EXITS_MWAIT && ioctl(vm, KVM_ENABLE_CAP, &mw) == 0;
	note("MWAIT in the guest: %d", mwait);
	long rs = ck(ioctl(kvm, KVM_GET_VCPU_MMAP_SIZE, 0), "size");
	struct { struct kvm_cpuid2 h; struct kvm_cpuid_entry2 e[256]; } *id = calloc(1, sizeof *id), *id2 = malloc(sizeof *id);
	id->h.nent = 256; ck(ioctl(kvm, KVM_GET_SUPPORTED_CPUID, id), "cpuid");
	for (int c = 0; c < ncpu; c++) {
		vcpu[c] = ck(ioctl(vm, KVM_CREATE_VCPU, (long)c), "vcpu"); runs[c] = mmap(0, rs, PROT_READ | PROT_WRITE, MAP_SHARED, vcpu[c], 0);
		memcpy(id2, id, sizeof *id); u32 k = 0;
		for (u32 i = 0; i < id->h.nent; i++) {
			struct kvm_cpuid_entry2 e = id->e[i]; u32 a, b, cc, dd;
			if ((e.function & 0xf0000000) == 0x40000000) continue;		/* no hypervisor signature: act like the bare board */
			__cpuid_count(e.function, e.index, a, b, cc, dd);
			if (e.function == 1) { e.eax = a; e.ecx &= ~(1u << 31); e.ebx = (b & 0xffffff) | c << 24; e.edx |= 1 << 28; if (mwait) e.ecx |= 8; }
			if (e.function == 0xb) continue;		/* written below, KVM lists only a part of it */
			if (e.function == 0x8000001d || e.function == 4) { e.eax = a; e.ebx = b; e.ecx = cc; e.edx = dd; }
			if (realsmi && getenv("NOCET") && e.function == 7 && e.index == 0) { e.ecx &= ~(1u << 7); e.edx &= ~(1u << 20); }
			if (realsmi && getenv("NOCET") && e.function == 0xd && e.index == 1) e.ecx &= ~0x1800u;
			if (e.function == 5) { e.eax = a; e.ebx = b; e.ecx = cc; e.edx = dd; }
			if (e.function == 0x80000007) e.edx |= dd & 0x780;	/* P-states, boost, invariant TSC, APERF */
			if (e.function == 0x80000008) { e.ecx = cc; }
			if (e.function == 0x8000001e) { e.eax = c; e.ebx = 0x100 | c >> 1; e.ecx = 0; }
			if (e.function >= 0x80000002 && e.function <= 0x80000006) { e.eax = a; e.ebx = b; e.ecx = cc; e.edx = dd; }
			if (e.function == 0x80000001) { e.ecx |= cc & (1 << 22); }
			if (e.function == 0x80000021) e.eax |= a & (1 << 6);
			id2->e[k++] = e;
		}
		for (u32 i = 0; i < 3; i++) {
			struct kvm_cpuid_entry2 e = { .function = 0xb, .index = i, .flags = KVM_CPUID_FLAG_SIGNIFCANT_INDEX }; u32 dd;
			__cpuid_count(0xb, i, e.eax, e.ebx, e.ecx, dd); e.edx = c; id2->e[k++] = e;
		}
		id2->h.nent = k; ck(ioctl(vcpu[c], KVM_SET_CPUID2, id2), "set cpuid");
		/* MTRRs, PAT and microcode level as coreboot left them on this thread */
		static const u32 li[] = { 0x250, 0x258, 0x259, 0x268, 0x269, 0x26a, 0x26b, 0x26c, 0x26d, 0x26e, 0x26f, 0x2ff };
		for (int i = 0; i < 28; i++) {
			struct { struct kvm_msrs h; struct kvm_msr_entry e; } m = { .h.nmsrs = 1, .e.index = i < 16 ? 0x200 + (u32)i : li[i - 16] }; u64 *v = msr(c, m.e.index, 0);
			if (!v) continue; m.e.data = *v; u64 *sc = msr(c, 0xc0010010, 0);
			if (m.e.index >= 0x250 && m.e.index < 0x270 && sc && !(*sc >> 19 & 1)) m.e.data &= ~0x1818181818181818ull;	/* SYSCFG hides the RdMem/WrMem bits */
			 if (ioctl(vcpu[c], KVM_SET_MSRS, &m) != 1) printf("[board_kvm] thread %d: KVM refuses MTRR %x = %llx\n", c, m.e.index, m.e.data);
		}
		if (realsmi) { u64 *v = msr(c, 0xc0010111, 0); struct { struct kvm_msrs h; struct kvm_msr_entry e; } m = { .h.nmsrs = 1, .e.index = 0x9e, .e.data = v ? *v : 0x30000 }; if (ioctl(vcpu[c], KVM_SET_MSRS, &m) != 1) printf("[board_kvm] SMBASE not accepted\n"); }
	}
	struct kvm_sregs s; struct kvm_regs r = { 0 };
	ck(ioctl(vcpu[0], KVM_GET_SREGS, &s), "sregs");
	struct kvm_segment cs = { .base = 0, .limit = 0xffffffff, .selector = reg[13], .type = 11, .present = 1, .db = 1, .s = 1, .g = 1 }, ds = cs; ds.type = 3; ds.selector = reg[14];
	s.cs = cs; s.ds = s.es = s.fs = s.gs = s.ss = ds; s.gdt.base = reg[16]; s.gdt.limit = lim[0]; s.idt.base = reg[17]; s.idt.limit = lim[1];
	s.cr0 = reg[10] & ~0x80000000ull; s.cr4 = 0x600; s.efer = 0;
	if (reg[10] >> 31) printf("[board_kvm] coreboot left paging on\n");
	ck(ioctl(vcpu[0], KVM_SET_SREGS, &s), "set sregs");
	r.rip = reg[0]; r.rax = reg[1]; r.rbx = reg[2]; r.rcx = reg[3]; r.rdx = reg[4]; r.rsi = reg[5]; r.rdi = reg[6]; r.rbp = reg[7]; r.rsp = reg[8]; r.rflags = 2;
	ck(ioctl(vcpu[0], KVM_SET_REGS, &r), "set regs");
	struct sigaction sa = { .sa_handler = kick }; sigaction(SIGUSR1, &sa, 0); setvbuf(stdout, 0, _IOFBF, 1 << 16);
	pthread_t hp; pthread_create(&hp, 0, hpet_thread, 0);
	for (int c = 0; c < ncpu; c++) pthread_create(&th[c], 0, cpu_thread, (void *)(intptr_t)c);
	while (!finished) { usleep(20000); if (now() - t0 > secs) { pthread_mutex_lock(&big); finish("time is up", 1); pthread_mutex_unlock(&big); } }
	for (int k = 0; k < 20; k++) { for (int c = 0; c < ncpu; c++) pthread_kill(th[c], SIGUSR1); usleep(5000); }
	for (int c = 0; c < ncpu; c += 1) if (c == 0 && code) { ioctl(vcpu[c], KVM_GET_REGS, &r); ioctl(vcpu[c], KVM_GET_SREGS, &s); printf("[board_kvm] thread 0: rip %llx rsp %llx cr3 %llx cs %x if %lld\n", r.rip, r.rsp, s.cr3, s.cs.selector, r.rflags >> 9 & 1); }
	printf("[board_kvm] NVMe commands %d and %d, SMI commands %d, SMIs taken %d, exits of thread 0: %llu\n", nv[0].ncmd, nv[1].ncmd, smis, smidone, (unsigned long long)nexit[0]);
	printf("[board_kvm] CPPC mailbox %s, %d reads, %d writes\n", pcc ? "open" : "closed", npcc[0], npcc[1]);
	printf("[board_kvm] CMOS 00-df %s, RAM bytes 04-07: %02x %02x %02x %02x\n", memcmp(cmos, cmos0, 0xe0) ? "CHANGED" : "unchanged", cmos[4], cmos[5], cmos[6], cmos[7]);
	printf("[board_kvm] CMOS e0-ff:"); for (int i = 0xe0; i < 256; i++) printf(" %02x", cmos[i]); puts("");
	fflush(0); snprintf(path, 600, "%s/end.bin", argv[1]);
	if ((fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600)) >= 0) { if (pwrite(fd, ram + 0xbf000000, 0x1000000, 0) < 0) perror(path); close(fd); }
	_exit(code);
}
