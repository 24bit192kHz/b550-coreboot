/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Run a BIOS image the way the PSP starts it, on the real CPU, through /dev/kvm.
 *
 *   hook_kvm IMAGE FLASH out|- [key=value ...]
 *     IMAGE   the unpacked 0x62 image, placed so that it ends at 0x0a000000
 *     FLASH   32 MiB; the upper half is visible (read-only) at 0xff000000
 *     out     trace of every port, MMIO and MSR access that leaves the VM
 *   ap=1            start as an application processor (BSP bit clear)
 *   cmos=e3e4e5e6e7 hex bytes for CMOS bank 1, 0xe3 onwards (default: all zero)
 *   byte=IDX:VAL    set one byte of CMOS bank 1
 *   stuck=IDX       CMOS index that ignores writes
 *   poke=OFF:BYTE   change one flash byte (absolute offset, hex)
 *   stop=N          stop after N exits (default 20000)
 *   msr=FILE        saved MSR values ("0xINDEX 0xVALUE" anywhere in a line) for unknown MSRs
 *   hole=1          once state=IP is reached, take the switch's own 4 KiB page out of the VM
 *                   and go on; whoever reads it later shows up in the trace as "mmio-r 9ffa..."
 *   state=IP        print the CPU state when that linear address is reached
 *
 * Reads the model does not know return all ones (ports, MMIO) or zero (MSRs). Code that polls
 * one address gets a different answer every 16 reads, so that it goes on. All of this is the
 * same in every run, so two runs of the same code give the same trace.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/kvm.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <signal.h>

#define IMAGE_END 0x0a000000u
#define DRAM (256u << 20)
#define MAXCPUID 256
#define HOLE 0x09ffa000u

static uint8_t cmos[256];
static int kvm, vm, cpu, stuck = -1;
static uint8_t *first;	/* DRAM as loaded */
static FILE *tr;

static void die(const char *s) { perror(s); exit(2); }
static int kioctl(int fd, unsigned long r, void *a, const char *n)
{
	int x = ioctl(fd, r, a);
	if (x < 0) die(n);
	return x;
}
static uint8_t *load(const char *p, size_t want, size_t *len)
{
	FILE *f = fopen(p, "rb");
	if (!f) die(p);
	fseek(f, 0, SEEK_END);
	*len = ftell(f);
	rewind(f);
	if (want && *len != want) { fprintf(stderr, "%s: wrong size\n", p); exit(2); }
	uint8_t *b = malloc(*len);
	if (fread(b, 1, *len, f) != *len) die(p);
	fclose(f);
	return b;
}
static uint64_t sum(const uint8_t *p, size_t n)
{
	uint64_t h = 1469598103934665603ull;
	for (size_t i = 0; i < n; i++) h = (h ^ p[i]) * 1099511628211ull;
	return h;
}
static void state(const char *tag, uint8_t *ram)
{
	struct kvm_regs r; struct kvm_sregs s; struct kvm_debugregs d; struct kvm_fpu f;
	kioctl(cpu, KVM_GET_REGS, &r, "regs"); kioctl(cpu, KVM_GET_SREGS, &s, "sregs");
	kioctl(cpu, KVM_GET_DEBUGREGS, &d, "dregs"); kioctl(cpu, KVM_GET_FPU, &f, "fpu");
	printf("%s rip %llx rax %llx rbx %llx rcx %llx rdx %llx rsi %llx rdi %llx rsp %llx rbp %llx if %d\n", tag,
	       r.rip, r.rax, r.rbx, r.rcx, r.rdx, r.rsi, r.rdi, r.rsp, r.rbp, !!(r.rflags & 0x200));
#define SEG(n) printf("  " #n " %x:%llx+%x t%x s%d db%d g%d", s.n.selector, s.n.base, s.n.limit, s.n.type, s.n.s, s.n.db, s.n.g)
	SEG(cs); SEG(ds); SEG(es); puts(""); SEG(ss); SEG(fs); SEG(gs); puts("");
	printf("  gdt %llx+%x idt %llx+%x cr0 %llx cr3 %llx cr4 %llx efer %llx dr7 %llx dr0 %llx fpu %llx\n",
	       s.gdt.base, s.gdt.limit, s.idt.base, s.idt.limit, s.cr0, s.cr3, s.cr4, s.efer, d.dr7, d.db[0],
	       (unsigned long long)sum((void *)&f, sizeof f));
	unsigned changed = 0;
	for (size_t i = 0; i < DRAM; i++) changed += ram[i] != first[i];
	printf("  dram bytes changed %u\n", changed);
}
/* What an unknown address reads as: all ones at first, then other patterns if polled */
static uint32_t answer(uint64_t a)
{
	static const uint32_t v[] = { 0xffffffff, 0, 0x01010101, 0x80808080, 0x02020202, 0x40404040, 0x04040404, 0x20202020, 0x10101010, 0x08080808 };
	static struct { uint64_t a; unsigned n; } t[4096];
	unsigned h = (a * 2654435761u >> 7) & 4095;
	if (t[h].a != a) { t[h].a = a; t[h].n = 0; }
	return v[t[h].n++ / 16 % 10];
}
static struct { uint32_t i; uint64_t v; } msrs[1024];
static int nmsr;
static uint64_t *msr(uint32_t i)
{
	for (int k = 0; k < nmsr; k++) if (msrs[k].i == i) return &msrs[k].v;
	if (nmsr == 1024) return &msrs[1023].v;
	msrs[nmsr].i = i; msrs[nmsr].v = 0;
	return &msrs[nmsr++].v;
}
static void load_msrs(const char *p)
{
	char l[256]; FILE *f = fopen(p, "r");
	if (!f) die(p);
	while (fgets(l, sizeof l, f)) {
		uint64_t v[2]; int k = 0;
		for (char *t = strtok(l, " \t:=\n"); t && k < 2; t = strtok(0, " \t:=\n")) { char *e; uint64_t x = strtoull(t, &e, 16); if (!*e && e - t >= 2) v[k++] = x; }
		if (k == 2) *msr(v[0]) = v[1];
	}
	fclose(f);
}
static void alarmed(int s) { (void)s; }

int main(int argc, char **argv)
{
	int ap = 0, hole = 0; long stop = 20000; uint32_t at = 0; size_t n, fn;
	if (argc < 4) { fprintf(stderr, "see the source\n"); return 2; }
	uint8_t *image = load(argv[1], 0, &n), *flash = load(argv[2], 32u << 20, &fn);
	tr = strcmp(argv[3], "-") ? fopen(argv[3], "w") : fopen("/dev/null", "w");
	for (int i = 4; i < argc; i++) {
		char *v = strchr(argv[i], '=');
		if (!v) return 2;
		v++;
		if (!strncmp(argv[i], "ap=", 3)) ap = atoi(v);
		else if (!strncmp(argv[i], "byte=", 5)) { char *c; unsigned o = strtoul(v, &c, 16); cmos[o & 255] = strtoul(c + 1, 0, 16); }
		else if (!strncmp(argv[i], "hole=", 5)) hole = atoi(v);
		else if (!strncmp(argv[i], "msr=", 4)) load_msrs(v);
		else if (!strncmp(argv[i], "stop=", 5)) stop = atol(v);
		else if (!strncmp(argv[i], "stuck=", 6)) stuck = strtol(v, 0, 16);
		else if (!strncmp(argv[i], "state=", 6)) at = strtoul(v, 0, 16);
		else if (!strncmp(argv[i], "poke=", 5)) { char *c; unsigned long o = strtoul(v, &c, 16); flash[o] = strtoul(c + 1, 0, 16); }
		else if (!strncmp(argv[i], "cmos=", 5)) for (int k = 0; v[2 * k] && v[2 * k + 1]; k++) { char t[3] = { v[2 * k], v[2 * k + 1], 0 }; cmos[0xe3 + k] = strtoul(t, 0, 16); }
		else return 2;
	}
	if ((kvm = open("/dev/kvm", O_RDWR)) < 0) die("/dev/kvm");
	if ((vm = ioctl(kvm, KVM_CREATE_VM, 0ul)) < 0) die("vm");
	uint8_t *ram = mmap(0, DRAM, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	uint8_t *rom = mmap(0, 16u << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	memcpy(ram + IMAGE_END - n, image, n);
	memcpy(rom, flash + (16u << 20), 16u << 20);
	first = malloc(DRAM); memcpy(first, ram, DRAM);
	struct kvm_userspace_memory_region m0 = { 0, 0, 0, HOLE, (uintptr_t)ram };
	struct kvm_userspace_memory_region m2 = { 2, 0, HOLE, 4096, (uintptr_t)ram + HOLE };
	struct kvm_userspace_memory_region m3 = { 3, 0, HOLE + 4096, DRAM - HOLE - 4096, (uintptr_t)ram + HOLE + 4096 };
	struct kvm_userspace_memory_region m1 = { 1, KVM_MEM_READONLY, 0xff000000u, 16u << 20, (uintptr_t)rom };
	kioctl(vm, KVM_SET_TSS_ADDR, (void *)0xf0000000ul, "tss");
	kioctl(vm, KVM_SET_USER_MEMORY_REGION, &m0, "ram"); kioctl(vm, KVM_SET_USER_MEMORY_REGION, &m1, "rom");
	kioctl(vm, KVM_SET_USER_MEMORY_REGION, &m2, "ram2"); kioctl(vm, KVM_SET_USER_MEMORY_REGION, &m3, "ram3");
	struct kvm_enable_cap cap = { .cap = KVM_CAP_X86_USER_SPACE_MSR, .args = { KVM_MSR_EXIT_REASON_UNKNOWN | KVM_MSR_EXIT_REASON_INVAL | KVM_MSR_EXIT_REASON_FILTER } };
	kioctl(vm, KVM_ENABLE_CAP, &cap, "msr exits");
	if ((cpu = ioctl(vm, KVM_CREATE_VCPU, 0ul)) < 0) die("vcpu");
	size_t rs = kioctl(kvm, KVM_GET_VCPU_MMAP_SIZE, 0, "size");
	struct kvm_run *run = mmap(0, rs, PROT_READ | PROT_WRITE, MAP_SHARED, cpu, 0);
	struct { struct kvm_cpuid2 h; struct kvm_cpuid_entry2 e[MAXCPUID]; } *id = calloc(1, sizeof *id);
	id->h.nent = MAXCPUID;
	kioctl(kvm, KVM_GET_SUPPORTED_CPUID, id, "cpuid"); 
	/* KVM fills in the APIC ID of the host CPU that happens to run this, and the stock code uses it */
	for (unsigned i = 0; i < id->h.nent; i++) {
		struct kvm_cpuid_entry2 *e = &id->e[i];
		if (e->function == 1) e->ebx = (e->ebx & 0xffffff) | ap << 24;
		if (e->function == 0xb || e->function == 0x1f) e->edx = ap;
		if (e->function == 0x8000001e) { e->eax = ap; e->ebx &= ~0xffu; }
	}
	kioctl(cpu, KVM_SET_CPUID2, id, "set cpuid");

	struct kvm_sregs s; struct kvm_regs r;
	kioctl(cpu, KVM_GET_SREGS, &s, "sregs"); kioctl(cpu, KVM_GET_REGS, &r, "regs");
	s.cs.selector = 0xf000; s.cs.base = IMAGE_END - 0x10000;
	s.apic_base = 0xfee00800 | (ap ? 0 : 0x100);
	r.rip = 0xfff0; r.rdx = 0x00a20f12; r.rax = 0;
	kioctl(cpu, KVM_SET_SREGS, &s, "set sregs"); kioctl(cpu, KVM_SET_REGS, &r, "set regs");
	struct kvm_guest_debug g = { 0 };
	if (at) { g.control = KVM_GUESTDBG_ENABLE | KVM_GUESTDBG_USE_HW_BP; g.arch.debugreg[0] = at; g.arch.debugreg[7] = 0x402; kioctl(cpu, KVM_SET_GUEST_DEBUG, &g, "bp"); }

	struct sigaction sa = { .sa_handler = alarmed };
	sigaction(SIGALRM, &sa, 0); alarm(12);
	uint8_t idx = 0; uint32_t cf8 = 0; long k = 0; const char *why = "stop count reached";
	for (; k < stop; k++) {
		if (ioctl(cpu, KVM_RUN, 0) < 0) { if (errno == EINTR) { why = "12 s without an end"; break; } die("run"); }
		if (run->exit_reason == KVM_EXIT_DEBUG) {
			state("STATE", ram); g.control = 0; kioctl(cpu, KVM_SET_GUEST_DEBUG, &g, "bp off");
			why = "state reached";
			if (!hole) break;
			m2.memory_size = 0; kioctl(vm, KVM_SET_USER_MEMORY_REGION, &m2, "hole");
			why = "stop count reached"; k--; continue;
		} else if (run->exit_reason == KVM_EXIT_IO) {
			uint8_t *p = (uint8_t *)run + run->io.data_offset; int w = run->io.size; uint16_t port = run->io.port;
			for (unsigned c = 0; c < run->io.count; c++, p += w) {
				uint32_t v = 0;
				if (run->io.direction == KVM_EXIT_IO_OUT) {
					memcpy(&v, p, w);
					if (port == 0x72) idx = v;
					else if (port == 0x73) { if (idx != stuck) cmos[idx] = v; }
					else if (port == 0xcf8 && w == 4) cf8 = v;
				} else {
					v = port == 0x73 ? cmos[idx] : port == 0x72 ? idx : port == 0xcf8 ? cf8 : port == 0xcfc ? answer(0x100000000ull | cf8) : answer(0x200000000ull | port);
					memcpy(p, &v, w);
				}
				fprintf(tr, "%s %x/%d %x\n", run->io.direction ? "out" : "in", port, w, w == 4 ? v : v & ((1u << 8 * w) - 1));
			}
		} else if (run->exit_reason == KVM_EXIT_MMIO) {
			uint64_t v = 0;
			if (run->mmio.is_write) memcpy(&v, run->mmio.data, run->mmio.len); else { v = answer(run->mmio.phys_addr); v |= v << 32; memcpy(run->mmio.data, &v, 8); }
			fprintf(tr, "%s %llx/%d %llx\n", run->mmio.is_write ? "mmio-w" : "mmio-r", run->mmio.phys_addr, run->mmio.len, (unsigned long long)v);
		} else if (run->exit_reason == KVM_EXIT_X86_RDMSR) { run->msr.data = *msr(run->msr.index); run->msr.error = 0; fprintf(tr, "rdmsr %x\n", run->msr.index);
		} else if (run->exit_reason == KVM_EXIT_X86_WRMSR) { run->msr.error = 0; *msr(run->msr.index) = run->msr.data; fprintf(tr, "wrmsr %x %llx\n", run->msr.index, run->msr.data);
		} else if (run->exit_reason == KVM_EXIT_HLT) { why = "hlt"; break;
		} else if (run->exit_reason == KVM_EXIT_SHUTDOWN) { why = "TRIPLE FAULT"; break;
		} else { static char b[64]; snprintf(b, 64, "exit reason %d", run->exit_reason); why = b; break; }
	}
	kioctl(cpu, KVM_GET_REGS, &r, "regs");
	printf("END %s after %ld exits, rip %llx, cmos e3-e7 %02x %02x %02x %02x %02x f0 %02x f1 %02x\n", why, k, r.rip,
	       cmos[0xe3], cmos[0xe4], cmos[0xe5], cmos[0xe6], cmos[0xe7], cmos[0xf0], cmos[0xf1]);
	return 0;
}
