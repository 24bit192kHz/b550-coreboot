/* SPDX-License-Identifier: GPL-2.0-only */
/* Runs the real flash_log.c against a model of the 32 MiB chip: NOR AND-programming, page
   wrap, WEL/WIP, 70-byte controller FIFO. Any other opcode is an error. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <spi-generic.h>
#include <fmap.h>
#include <console/flash.h>
#define CHIP (32u<<20)
/* -DDUAL: the area of the dual image in the lower half of the chip */
#ifdef DUAL
#define LOG 0xa10000u
#define LOGSZ 0x80000u
#else
#define LOG 0x1a41000u
#define LOGSZ 0x7f000u
#endif
static unsigned char *chip,*orig; static int wel,wip,programs; static int fail_after=-1;
int fmap_locate_area(const char*n,struct region*r){assert(!strcmp(n,"CONSOLE"));r->offset=0xa41000;r->size=LOGSZ;return 0;}
int spi_setup_slave(unsigned b,unsigned c,struct spi_slave*s){assert(c==0);return 0;}
int spi_xfer_vector(const struct spi_slave*s,struct spi_op*o,size_t n){
	const unsigned char*t=o[0].dout;size_t tl=o[0].bytesout,rl=n>1?o[1].bytesin:0;unsigned char*r=n>1?o[1].din:0;
	assert(tl-1+rl<=70);
	if(fail_after==0)return -1; if(fail_after>0)fail_after--;
	unsigned a=tl>=5?(unsigned)t[1]<<24|t[2]<<16|t[3]<<8|t[4]:0;
	switch(t[0]){
	case 0x05:assert(rl==1);*r=0x40|(wel<<1)|(wip>0);if(wip>0&&--wip==0)wel=0;return 0;
	case 0x06:assert(!wip&&tl==1&&!rl);wel=1;return 0;
	case 0x13:assert(!wip&&tl==5&&a+rl<=CHIP);memcpy(r,chip+a,rl);return 0;
	case 0x12:assert(!wip&&wel&&tl>5&&!rl);
		for(size_t i=5;i<tl;i++){unsigned p=(a&~255u)|((a+i-5)&255);assert(p>=LOG&&p<LOG+LOGSZ);assert(chip[p]==0xff);chip[p]&=t[i];}
		wip=3;programs++;return 0;
	default:fprintf(stderr,"forbidden opcode %02x\n",t[0]);abort();}
}
void count_unlogged_line(void){}
static void put(const char*s){while(*s)flashconsole_tx_byte(*s++);}
static void outside(void){assert(!memcmp(chip,orig,LOG)&&!memcmp(chip+LOG+LOGSZ,orig+LOG+LOGSZ,CHIP-LOG-LOGSZ));}
int main(int c,char**v){
	chip=malloc(CHIP);orig=malloc(CHIP);FILE*f=fopen(v[1],"rb");assert(f&&fread(orig,1,CHIP,f)==CHIP);memcpy(chip,orig,CHIP);
	for(unsigned i=0;i<LOGSZ;i++)assert(chip[LOG+i]==0xff);
	char line[400];size_t total=0;int boots=0;
	/* three stages per boot, random line lengths, log appended across boots */
	for(int st=0;st<12;st++){flashconsole_init();if(st%3==0)boots++;
		for(int i=0;i<200;i++){int n=rand()%300;for(int k=0;k<n;k++)line[k]='a'+(i+k)%26;sprintf(line+n,"|%d.%d\n",st,i);put(line);total+=strlen(line);}}
	outside();char tag[32];for(int st=0;st<12;st++)for(int i=0;i<200;i++){sprintf(tag,"|%d.%d\n",st,i);assert(memmem(chip+LOG,LOGSZ,tag,strlen(tag)));}
	size_t n=0;for(unsigned i=0;i<LOGSZ;i++)n+=chip[LOG+i]!=0xff;assert(n==total);
	printf("append: %zu bytes over %d boots, all present, %d programs\n",total,boots,programs);
	/* fill the region: must stop at its end */
	flashconsole_init();for(int i=0;i<20000;i++)put("0123456789012345678901234567890123456789012345678901234567890123456789\n");
	outside();assert(chip[LOG+LOGSZ-1]!=0xff);int p=programs;flashconsole_init();put("after full\n");assert(programs==p);outside();
	puts("full region: stops at the end, nothing written outside");
	/* controller errors at every point must stop logging, not loop or stray */
	for(int k=0;k<400;k++){memcpy(chip,orig,CHIP);wel=wip=0;fail_after=k;flashconsole_init();for(int i=0;i<20;i++)put("some line of text\n");outside();fail_after=-1;}
	puts("400 injected SPI failures: no stray write");return 0;}
