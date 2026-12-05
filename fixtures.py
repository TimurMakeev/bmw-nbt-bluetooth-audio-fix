"""Synthetic ELF fixtures: no firmware image or vehicle data."""
import struct
from prepare import AUDIO_CONTEXT

def elf_image(kind=2, base=0x08048000):
    b = bytearray(0x3000)
    b[:16] = b'\x7fELF\x01\x01\x01'+bytes(9)
    struct.pack_into('<HHIIIIIHHHHHH', b, 16, kind, 3, 1, 0, 52, 0, 0, 52, 32, 1, 0, 0, 0)
    struct.pack_into('<8I', b, 52, 1, 0, base, base, len(b), len(b), 5, 0x1000)
    return b

def audio_image(address=0xe939):
    b = elf_image(3, address-0x300)
    b[0x300:0x365] = AUDIO_CONTEXT
    b[0x365:0x369] = bytes.fromhex('8b542420')
    return bytes(b)

def timer_image(base=0x08048000):
    b = elf_image(base=base)
    def put(off, data): b[off:off+len(data)] = data
    def pointer(off): return struct.pack('<I', base+off)
    handler = 0x800
    prefix = bytes.fromhex('5589e583ec088b55088b420880787400742883787c00752283b88c000000067519c7450c000000008b42048b80a4020000894508c9')
    put(handler-11, bytes.fromhex('8344240484e90100000090'))
    put(handler, prefix+b'\xe9'+struct.pack('<i', 0x1200-(handler+len(prefix)+5))+b'\xc9\xc3')
    put(0x1200, bytes.fromhex('5589e557565383ec748b5d0868')+pointer(0x1840))
    put(0x1840, b'AuxIn_MediaPlayer::RequestPlay\0')
    put(0x1800, b'PlayStateMonitor\0')
    put(0x1408, pointer(handler-11))
    put(0x15ec, pointer(0x1000))
    put(0x500, b'\xc7\x43\x7c'+pointer(0x1400)+b'\xc7\x03'+pointer(0x1500)+bytes.fromhex('8d8364020000'))
    put(0x600, b'\x68'+pointer(0x1800))
    put(0x1000, bytes.fromhex('5589e55383ec108b5d0853e8')+bytes(4)+bytes.fromhex('8b430883c41080787400742683787c00752083bb700200000075175181c3640200006a01681027000053e8'))
    return bytes(b)
