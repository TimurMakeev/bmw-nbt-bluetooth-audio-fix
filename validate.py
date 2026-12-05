"""Read ELF32 metadata without executing QNX binaries."""
import hashlib
import json
import struct
from pathlib import Path

HERE=Path(__file__).resolve().parent

def elf(path):
    b=path.read_bytes()
    assert b[:6]==b'\x7fELF\x01\x01' and struct.unpack_from('<H',b,18)[0]==3
    phoff=struct.unpack_from('<I',b,28)[0];psz,pnum=struct.unpack_from('<HH',b,42)
    ph=[struct.unpack_from('<8I',b,phoff+i*psz) for i in range(pnum)]
    def off(v):
        for s in ph:
            if s[0]==1 and s[2]<=v<s[2]+s[4]:return s[1]+v-s[2]
        raise ValueError(hex(v))
    pd=next(s for s in ph if s[0]==2);dyn={};needed=[]
    for a in range(pd[1],pd[1]+pd[4],8):
        tag,val=struct.unpack_from('<II',b,a)
        if not tag:break
        if tag==1:needed.append(val)
        dyn[tag]=val
    def string(v):
        a=off(dyn[5])+v
        return b[a:b.index(0,a)].decode()
    count=struct.unpack_from('<II',b,off(dyn[4]))[1];symbols=[]
    for i in range(count):
        name,val,size,info,other,idx=struct.unpack_from('<IIIBBH',b,off(dyn[6])+i*dyn[11])
        symbols.append(dict(name=string(name),address=val,size=size,binding=info>>4,type=info&15,defined=bool(idx)))
    copies=[]
    if 17 in dyn:
        for pos in range(off(dyn[17]),off(dyn[17])+dyn[18],dyn[19]):
            address,info=struct.unpack_from('<II',b,pos)
            if info&255==5:copies.append(symbols[info>>8])
    interp=next((b[s[1]:s[1]+s[4]].rstrip(b'\0').decode() for s in ph if s[0]==3),None)
    return dict(symbols=symbols,needed=[string(n) for n in needed],copies=copies,interpreter=interp)
