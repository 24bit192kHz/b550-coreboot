/* SPDX-License-Identifier: GPL-2.0-only */
/* The whole "operating system" behind the kernel in tests/board_linux.sh: report, then switch off. */
#define _GNU_SOURCE
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/io.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
static void cat(const char *p, int max)
{
	int f = open(p, 0), n; char b[4096];
	if (f < 0) { printf("%s: missing\n", p); return; }
	printf("%s: ", p);
	while (max > 0 && (n = read(f, b, sizeof b)) > 0) { fwrite(b, 1, n < max ? n : max, stdout); max -= n; }
	close(f); puts("");
}
static void ls(const char *p)
{
	DIR *d = opendir(p); struct dirent *e;
	printf("%s:", p); if (d) { while ((e = readdir(d))) if (e->d_name[0] != '.') printf(" %s", e->d_name); closedir(d); } puts("");
}
int main(int argc, char **argv)
{
	static const char *mod[] = { "nvme-keyring", "nvme-auth", "nvme-core", "nvme", "acpi-cpufreq", "k10temp", "i2c-smbus", "i2c-piix4" };
	(void)argc; (void)argv;
	mkdir("/proc", 0755); mkdir("/sys", 0755); mkdir("/dev", 0755);
	mount("proc", "/proc", "proc", 0, 0); mount("sysfs", "/sys", "sysfs", 0, 0); mount("dev", "/dev", "devtmpfs", 0, 0);
	puts("\nLINUX-UP");
	for (unsigned i = 0; i < sizeof mod / sizeof *mod; i++) {
		char p[60]; snprintf(p, 60, "/%s.ko.zst", mod[i]); int f = open(p, 0);
		if (f >= 0) { if (syscall(SYS_finit_module, f, "", 4)) perror(mod[i]); close(f); }
	}
	fflush(stdout); sleep(3);
	cat("/sys/devices/system/cpu/online", 100); cat("/sys/firmware/efi/fw_platform_size", 20); cat("/proc/interrupts", 9000);
	cat("/proc/iomem", 12000); cat("/proc/ioports", 6000); cat("/proc/mtrr", 2000);
	ls("/sys/firmware/acpi/tables"); ls("/sys/bus/acpi/devices"); ls("/sys/bus/pci/devices"); ls("/sys/class/nvme"); ls("/sys/class/thermal"); ls("/sys/class/hwmon");
	for (int i = 0; i < 32; i++) {
		char p[80]; int v[4] = { -1, -1, -1, -1 }; static const char *w[] = { "highest_perf", "nominal_perf", "lowest_nonlinear_perf", "lowest_perf" };
		for (int k = 0; k < 4; k++) { snprintf(p, 80, "/sys/devices/system/cpu/cpu%d/acpi_cppc/%s", i, w[k]); FILE *g = fopen(p, "r"); if (g) { if (fscanf(g, "%d", &v[k]) != 1) v[k] = -2; fclose(g); } }
		if (v[0] != -1) printf("CPPC cpu%d %d %d %d %d\n", i, v[0], v[1], v[2], v[3]);
	}
	cat("/sys/devices/system/cpu/amd_pstate/status", 99); cat("/sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq", 99);
	cat("/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver", 99); cat("/sys/devices/system/cpu/cpu31/cpufreq/scaling_available_frequencies", 99);
	cat("/sys/devices/system/cpu/cpu0/cpuidle/state1/desc", 99); cat("/sys/devices/system/cpu/cpu0/cpuidle/state2/desc", 99); cat("/sys/devices/system/clocksource/clocksource0/current_clocksource", 99);
	cat("/sys/power/state", 99); cat("/sys/power/mem_sleep", 99); cat("/sys/class/dmi/id/board_name", 99); cat("/sys/class/dmi/id/bios_vendor", 99); cat("/proc/meminfo", 90);
	DIR *pd = opendir("/sys/bus/pci/devices"); struct dirent *pe;
	while (pd && (pe = readdir(pd))) {              /* graphics card: addresses and sizes of its memory windows */
		char p[90], c[20] = ""; snprintf(p, 90, "/sys/bus/pci/devices/%.20s/class", pe->d_name); FILE *g = fopen(p, "r"); if (!g) continue;
		if (fgets(c, 20, g) && !strncmp(c, "0x03", 4)) {
			snprintf(p, 90, "/sys/bus/pci/devices/%.20s/resource", pe->d_name); FILE *r = fopen(p, "r"); unsigned long long a, b, fl;
			for (int k = 0; r && k < 7 && fscanf(r, "%llx %llx %llx", &a, &b, &fl) == 3; k++) if (b) printf("GPU %s BAR%d %llx-%llx\n", pe->d_name, k, a, b);
			if (r) fclose(r);
			snprintf(p, 90, "/sys/bus/pci/devices/%.20s/current_link_speed", pe->d_name); cat(p, 60);
		}
		fclose(g);
	}
	int f = open("/dev/nvme0n1", 0); static unsigned char b[1 << 20]; unsigned long h = 5381; int n = f < 0 ? -1 : (int)read(f, b, sizeof b);
	for (int i = 0; i < n; i++) h = h * 33 + b[i];
	printf("NVME-READ %d bytes sum %016lx\n", n, h);
	for (int k = 0; k < 8; k++) {                      /* SMBIOS memory devices */
		char p[80]; unsigned char d[512]; snprintf(p, 80, "/sys/firmware/dmi/entries/17-%d/raw", k);
		int g = open(p, 0), m = g < 0 ? -1 : (int)read(g, d, sizeof d - 1); if (g >= 0) close(g); if (m < 0x22) continue;
		d[m] = 0; const char *s = (char *)d + d[1]; for (int j = 1; j < d[0x1a] && *s; j++) s += strlen(s) + 1;
		printf("DIMM %d: %d MB, speed %d, configured %d MT/s, part %s\n", k, d[0xc] | d[0xd] << 8, d[0x15] | d[0x16] << 8, d[0x20] | d[0x21] << 8, d[0x1a] ? s : "-");
	}
	if (!ioperm(0x72, 2, 1)) { printf("CMOS"); for (int i = 0xe0; i < 0x100; i++) { outb(i, 0x72); printf(" %02x", inb(0x73)); } puts(""); }
	puts("TEST-DONE"); fflush(stdout); sync(); sleep(1); reboot(RB_POWER_OFF); sleep(5); reboot(RB_AUTOBOOT); return 0;
}
