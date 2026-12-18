"""Offline structural refusals and execution of installed NBT instructions."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from prepare import Elf, Unsupported, audio_plan, timer_plan, unpack, write_plan
from unicorn import Uc, UC_ARCH_X86, UC_MODE_32
from unicorn.x86_const import UC_X86_REG_EAX, UC_X86_REG_EBX, UC_X86_REG_EDX, UC_X86_REG_ESP, UC_X86_REG_ESI, UC_X86_REG_EDI, UC_X86_REG_EBP

from fixtures import audio_image, timer_image
LIB = audio_image()
OLD = timer_image()

def write32(u,a,v):u.mem_write(a,struct.pack('<I',v&0xffffffff))
def read32(u,a):return struct.unpack('<I',u.mem_read(a,4))[0]


def audio_machine(patched):
    r=audio_plan(LIB)
    u=Uc(UC_ARCH_X86,UC_MODE_32)
    for addr,size in ((0xe000,0x2000),(0x100000,0x10000),(0x200000,0x10000),(0x300000,0x1000)):
        u.mem_map(addr,size)
    code=bytearray.fromhex(r['context'])
    if patched:code[:88]=bytes.fromhex(r['replacement'])
    # Include the unchanged instruction that restores EDX for later metadata.
    e=Elf(LIB);off=e.offset(0xe99e)
    code+=LIB[off:off+4]
    u.mem_write(r['va'],bytes(code))
    u.mem_write(0x300000,b'\xff\x05'+struct.pack('<I',0x200900)+b'\xc3')
    write32(u,0x200000,0x202000);write32(u,0x202044,0x300000)
    return u


def audio_step(u,flags,state,speed):
    sp=0x108000;obj=0x200000
    raw=bytearray(range(64))
    struct.pack_into('<III',raw,0,flags,state,speed&0xffffffff)
    u.mem_write(sp+0x10,bytes(raw))
    u.reg_write(UC_X86_REG_ESP,sp);u.reg_write(UC_X86_REG_EBX,obj);u.reg_write(UC_X86_REG_EAX,0)
    preserved=(UC_X86_REG_ESI,UC_X86_REG_EDI,UC_X86_REG_EBP)
    for reg in preserved:u.reg_write(reg,0x11335577)
    write32(u,0x200900,0)
    u.emu_start(0xe939,0xe9a2,count=100)
    assert u.reg_read(UC_X86_REG_ESP)==sp
    assert u.reg_read(UC_X86_REG_EBX)==obj
    assert u.reg_read(UC_X86_REG_EAX)==flags
    assert u.reg_read(UC_X86_REG_EDX)==struct.unpack_from('<I',raw,16)[0]
    assert all(u.reg_read(reg)==0x11335577 for reg in preserved)
    assert u.mem_read(sp+0x10,64)==bytes(raw), 'raw device status must not change'
    assert read32(u,obj+0xdc)==0
    return read32(u,obj+0x180),read32(u,obj+0x184),read32(u,0x200900)


class ExecutionTests(unittest.TestCase):
    def test_timer_conditions_and_stack(self):
        r=timer_plan(OLD)
        for enabled in (0,1):
            for activity in (0,2):
                for state in (4,6):
                    for patched in (False,True):
                        with self.subTest(enabled=enabled,activity=activity,state=state,patched=patched):
                            u=Uc(UC_ARCH_X86,UC_MODE_32)
                            u.mem_map(0x08000000,0x400000);u.mem_map(0x100000,0x10000)
                            u.mem_map(0x200000,0x10000);u.mem_map(0x300000,0x1000)
                            code=bytearray.fromhex(r['context'])
                            if patched:code[r['index']:r['index']+1]=bytes.fromhex(r['replacement'])
                            u.mem_write(r['va'],bytes(code))
                            target=r['evidence']['request_play_va']
                            u.mem_write(target,b'\xff\x05'+struct.pack('<I',0x200900)+b'\xc3')
                            obj,common,owner=0x200000,0x201000,0x202000
                            write32(u,obj+8,common);write32(u,obj+4,owner);write32(u,owner+0x2a4,0x203000)
                            u.mem_write(common+0x74,bytes([enabled]));write32(u,common+0x7c,activity);write32(u,common+0x8c,state)
                            sp=0x108000;write32(u,sp,0x300000);write32(u,sp+4,obj);write32(u,sp+8,0)
                            u.reg_write(UC_X86_REG_ESP,sp)
                            u.emu_start(r['va'],0x300000,count=100)
                            self.assertEqual(read32(u,0x200900),int(enabled and activity==0 and state==6 and not patched))
                            self.assertEqual(u.reg_read(UC_X86_REG_ESP),sp+4)

    def test_audio_flags_state_speed_and_stack(self):
        for patched in (False,True):
            u=audio_machine(patched)
            for flags in list(range(8))+list(range(0x100,0x108)):
                for state in range(8):
                    for speed in (0,1,1000,-1000,2000):
                        with self.subTest(flags=flags,state=state,speed=speed,patched=patched):
                            effective=speed if flags&5 else (-speed if flags&2 else (1000 if state==1 else 0))
                            local=state
                            if patched and state==2:local,effective=1,1000
                            self.assertEqual(audio_step(u,flags,state,speed),
                                             (local,effective&0xffffffff,int(effective==0)))

    def test_sequence_keeps_pause_audio_active(self):
        u=audio_machine(True)
        for state in (1,2,2,1,0,1,2):
            local,speed,flush=audio_step(u,0,state,0)
            if state==2:self.assertEqual((local,speed,flush),(1,1000,0))


if __name__=='__main__':unittest.main(verbosity=2)
