# SPDX-License-Identifier: GPL-2.0-only
import struct,sys,hashlib,collections
rom=open(sys.argv[1],'rb').read(); B=1<<24
u=lambda o:struct.unpack_from('<I',rom,o)[0]
N={0:'AMD public key',1:'PSP boot loader',2:'PSP secure OS',3:'PSP recovery boot loader',4:'PSP storage (NV data)',8:'SMU firmware',9:'secure debug key',0xa:'AMD public key, second',0xb:'soft fuses (a setting)',0xc:'secure OS: trustlets',0x12:'SMU firmware 2',0x13:'secure debug unlock',0x21:'wrapped key (iKEK)',0x22:'token unlock',0x24:'security policy',0x28:'driver entries of the secure OS',0x2a:'PCIe/USB PHY firmware (MP5?)',0x2d:'?',0x30:'ABL: RAM training',0x40:'pointer to level 2',0x42:'PHY firmware',0x43:'DXIO key',0x44:'USB PHY firmware',0x45:'security policy TOS',0x4e:'PMU key',0x50:'key database',0x51:'key database TOS',0x54:'RPMC NVRAM',
 0x60:'RAM settings (APCB)',0x61:'RAM results (APOB) place',0x62:'BIOS (coreboot)',0x63:'RAM results saved',0x64:'RAM training code',0x65:'RAM training data',0x66:'microcode',0x68:'RAM settings, copy',0x70:'pointer to level 2'}
def rd(o,bios):
    out=[]
    for i in range(u(o+8)):
        if bios:
            t,sub=rom[o+16+24*i],0; rf=rom[o+16+24*i+1]; f=rom[o+18+24*i]; sub=rom[o+19+24*i]&7; size,src=u(o+20+24*i),u(o+24+24*i)
            out.append((t,sub,f>>4,size,src))
        else: t,sub=rom[o+16+16*i],rom[o+17+16*i]; out.append((t,sub,0,u(o+20+16*i),u(o+24+16*i)))
    return out
tot=collections.Counter()
for name,o,b in (('PSP L1',0x10e9000,0),('PSP L2',0x14d1000,0),('BIOS L1',0x1279000,1),('BIOS L2',0x16d1000,1)):
    print('==',name)
    for t,sub,inst,size,src in rd(o,b):
        if size in(0,0xffffffff): print(f'{t:02x}.{sub} i{inst} {"-":>8} {src:08x} {N.get(t,"?")}'); continue
        d=rom[B+(src&0xffffff):][:size]; h=hashlib.sha256(d).hexdigest()[:8]; v=d[0x60:0x64][::-1].hex('.') if d[0x10:0x14]==b'$PS1' or b'$PS' in d[:0x20] else ''
        print(f'{t:02x}.{sub} i{inst} {size:8} {src:08x} {h} {v:12} {N.get(t,"?")}'); tot[name]+=size
print(dict(tot))
