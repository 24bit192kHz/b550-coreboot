/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * amdz < image > stream    compress as Gigabyte did: zlib, level 9, 32 KiB window, and blocks that end early
 *                          (tools/zlib-1.3.1-gigabyte.patch). Gives Gigabyte's own file bit for bit.
 * amdz -t image < stream   unpack the stream twice (zlib, and Mark Adler's puff, which shares no
 *                          code with it) and compare with the image.
 * Built against a patched copy of src/zlib-1.3.1, because the distribution's zlib is zlib-ng, another compressor.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "zlib.h"
#include "contrib/puff/puff.h"
#define MAX (8u << 20)
static unsigned char in[MAX], out[MAX], ref[MAX];
int main(int argc, char **argv)
{
	size_t n = fread(in, 1, MAX, stdin);
	z_stream z;
	memset(&z, 0, sizeof z);
	if (argc == 1) {
		if (deflateInit2(&z, 9, Z_DEFLATED, 15, 8, Z_DEFAULT_STRATEGY) != Z_OK) return 1;
		z.next_in = in; z.avail_in = n; z.next_out = out; z.avail_out = MAX;
		if (deflate(&z, Z_FINISH) != Z_STREAM_END) return 1;
		return fwrite(out, 1, z.total_out, stdout) != z.total_out;
	}
	FILE *f = fopen(argv[2], "rb");
	size_t want = f ? fread(ref, 1, MAX, f) : 0;
	uLongf len = MAX;
	if (uncompress(out, &len, in, n) != Z_OK || len != want || memcmp(out, ref, want)) { puts("zlib: MISMATCH"); return 1; }
	unsigned long pl = MAX, pn = n - 6;	/* puff takes raw deflate: 2 header, 4 checksum bytes less */
	memset(out, 0, MAX);
	if (puff(out, &pl, in + 2, &pn) || pl != want || pn != n - 6 || memcmp(out, ref, want)) { puts("puff: MISMATCH"); return 1; }
	return 0;
}
