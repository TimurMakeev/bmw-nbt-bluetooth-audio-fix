"""Fail-closed, local-only planner. Never modifies an ELF or contacts the car."""
import hashlib
import json
import re
import struct
import zlib
from pathlib import Path

# A version-independent instruction signature, also checked by the native helper.
AUDIO_CONTEXT = bytes.fromhex('8b5424148983dc0000008993800100008b442410f644241005740c8b542418899384010000eb10a80274128b542418f7da89938401000085d2741deb2883fa01750cc78384010000e8030000eb17c78384010000000000008b03538b5044ffd2598b442410')


class Unsupported(ValueError):
    pass


class MissingPlayStateMonitor(Unsupported):
    pass


class Elf:
    def __init__(self, data):
        self.b = data
        if len(data) < 52 or data[:6] != b'\x7fELF\x01\x01':
            raise Unsupported('Нужен ELF32 little-endian')
        self.kind, machine = struct.unpack_from('<HH', data, 16)
        if machine != 3 or self.kind not in (2, 3):
            raise Unsupported('Поддерживается только NBT x86 ET_EXEC/ET_DYN')
        pos = struct.unpack_from('<I', data, 28)[0]
        size, count = struct.unpack_from('<HH', data, 42)
        if size != 32 or not 0 < count < 100 or pos + count*size > len(data):
            raise Unsupported('Некорректная таблица ELF')
        self.segments = [struct.unpack_from('<8I', data, pos+i*size) for i in range(count)]
        for s in self.segments:
            if s[0] == 1 and s[1] + s[4] > len(data):
                raise Unsupported('Усечённый ELF')

    def va(self, offset, executable=False):
        for s in self.segments:
            if s[0] == 1 and s[1] <= offset < s[1]+s[4] and (not executable or s[6] & 1):
                return s[2] + offset - s[1]
        raise Unsupported('Адрес вне ожидаемого ELF-сегмента')

    def offset(self, address):
        for s in self.segments:
            if s[0] == 1 and s[2] <= address < s[2]+s[4]:
                return s[1] + address - s[2]
        raise Unsupported('Указатель вне ELF')

    def string(self, address):
        off = self.offset(address)
        end = self.b.find(b'\0', off, off+256)
        if end < 0:
            raise Unsupported('Нет ожидаемой строки')
        return self.b[off:end]


def unique(data, needle):
    offsets = [m.start() for m in re.finditer(re.escape(needle), data)]
    if len(offsets) != 1:
        raise Unsupported(f'Ожидалось одно совпадение, найдено {len(offsets)}')
    return offsets[0]


def record(elf, module, start, size, index, replacement, reason):
    context = elf.b[start:start+size]
    if len(context) != size or size > 128:
        raise Unsupported('Некорректный диапазон проверки')
    return dict(module=module, va=elf.va(start, True), index=index,
                original=context[index], replacement=replacement,
                context=context.hex(), reason=reason,
                sha256=hashlib.sha256(elf.b).hexdigest())


def audio_plan(data):
    e = Elf(data)
    start = unique(data, AUDIO_CONTEXT)
    address = e.va(start, True)
    # Rewrite a CALL-free 88-byte prefix, preserving the existing Flush callee,
    # its return address, and every entry/exit outside this prefix. PAUSED alone
    # becomes local PLAYING/1000; raw devctl payload on the stack is untouched.
    code = bytearray()
    labels, jumps = {}, []
    def emit(hex_string): code.extend(bytes.fromhex(hex_string))
    def label(name): labels[name] = len(code)
    def jump(op, target):
        code.extend((op, 0)); jumps.append((len(code)-1, target))
    emit('8b542414 8983dc000000 899380010000 8b442410')
    emit('83fa02')                       # cmp edx, PAUSED
    jump(0x75, 'normal')
    emit('ff8b80010000')                 # local state 2 -> 1, under original mutex
    emit('bae8030000')                   # local speed 1000
    jump(0xeb, 'store')
    label('normal')
    emit('a805')                        # original flags & 5
    jump(0x74, 'reverse')
    emit('8b542418')
    jump(0xeb, 'store')
    label('reverse')
    emit('a802')
    jump(0x74, 'state')
    emit('8b542418 f7da')
    jump(0xeb, 'store')
    label('state')
    emit('83fa01 ba00000000')
    jump(0x75, 'store')
    emit('bae8030000')
    label('store')
    emit('899384010000 85d2')
    jump(0x74, 'flush')
    jump(0xeb, 'continue')
    labels.update(flush=88, **{'continue': 101})
    for pos, target in jumps:
        delta = labels[target]-pos-1
        if not -128 <= delta <= 127: raise Unsupported('Неверный переход аудиопатча')
        code[pos] = delta & 255
    if len(code) > 88: raise Unsupported('Аудиопатч не помещается')
    code.extend(b'\x90'*(88-len(code)))
    context = data[start:start+101]
    if e.va(start+100, True) != address+100:
        raise Unsupported('Audio context crosses executable ELF segments')
    if len(context) != 101 or context[88:] != bytes.fromhex('8b03538b5044ffd2598b442410'):
        raise Unsupported('Не совпал неизменяемый вызов Flush')
    return dict(module='libNmeAvrcp.so', va=address, index=0, width=88,
                original=context[:88].hex(), replacement=bytes(code).hex(),
                context=context.hex(), sha256=hashlib.sha256(data).hexdigest(),
                reason='PAUSED -> local PLAYING/1000; keep raw status and other states unchanged',
                evidence=dict(raw_state_offset=0x14, paused_state=2,
                              local_state_offset=0x180, local_speed_offset=0x184,
                              unchanged_flush_va=address+88, continuation_va=address+101))


def timer_plan(data):
    e = Elf(data)
    if e.kind != 2:
        raise Unsupported('NBTMediaMainApp должен быть ET_EXEC')
    marker = b'PlayStateMonitor\0'
    if marker not in data:
        raise MissingPlayStateMonitor('В NBTMediaMainApp не найден PlayStateMonitor.')
    name = unique(data, marker)
    # Entire timer handler, except the relocation-dependent tail-jump displacement.
    prefix = bytes.fromhex('5589e583ec088b55088b420880787400742883787c00752283b88c000000067519c7450c000000008b42048b80a4020000894508c9')
    h = unique(data, prefix)
    j = h + len(prefix)
    if data[j] != 0xe9 or data[j+5:j+7] != b'\xc9\xc3':
        raise Unsupported('Не совпал хвост обработчика PlayStateMonitor')
    target = e.va(j, True) + 5 + struct.unpack_from('<i', data, j+1)[0]
    dest = e.offset(target)
    entry = bytes.fromhex('5589e557565383ec748b5d0868')
    if data[dest:dest+len(entry)] != entry:
        raise Unsupported('Не совпал пролог RequestPlay')
    if e.string(struct.unpack_from('<I', data, dest+len(entry))[0]) != b'AuxIn_MediaPlayer::RequestPlay':
        raise Unsupported('Переход ведёт не в RequestPlay')
    # The timer consumer must point to the exact adjustor thunk preceding the handler.
    thunk = bytes.fromhex('8344240484e90100000090')
    if data[h-11:h] != thunk:
        raise Unsupported('Не совпал IHBTimerConsumer thunk')
    consumer_slot = unique(data, struct.pack('<I', e.va(h-11, True)))
    consumer_table = e.va(consumer_slot)-8
    name_ref = unique(data, b'\x68'+struct.pack('<I', e.va(name)))
    constructor_region = data[max(0, name_ref-512):name_ref]
    if b'\xc7\x43\x7c'+struct.pack('<I', consumer_table) not in constructor_region:
        raise Unsupported('Имя таймера не связано с проверенным обработчиком')
    if bytes.fromhex('8d8364020000') not in constructor_region:
        raise Unsupported('Не совпало поле таймера this+0x264')
    # Pause callback must arm the same timer for 10000 and use the same common state fields.
    pause_start = bytes.fromhex('5589e55383ec108b5d0853e8')
    pause_tail = bytes.fromhex('8b430883c41080787400742683787c00752083bb700200000075175181c3640200006a01681027000053e8')
    p = unique(data, pause_tail)-len(pause_start)-4
    if data[p:p+len(pause_start)] != pause_start:
        raise Unsupported('Не совпал обработчик PAUSED')
    # The vtable containing the pause callback must be installed by that constructor.
    pause_slot = unique(data, struct.pack('<I', e.va(p, True)))
    class_table = e.va(pause_slot)-0xec
    if b'\xc7\x03'+struct.pack('<I', class_table) not in constructor_region:
        raise Unsupported('Таймер и PAUSED принадлежат разным классам')
    r = record(e, 'NBTMediaMainApp', h, j+7-h, j-h, 0xc3,
               'Return from PlayStateMonitor instead of tail-calling RequestPlay')
    r['evidence'] = dict(timer_name_va=e.va(name), pause_va=e.va(p),
                         request_play_va=target, consumer_vtable=consumer_table,
                         class_vtable=class_table)
    r['width'] = 1
    r['original'] = f"{r['original']:02x}"
    r['replacement'] = f"{r['replacement']:02x}"
    return r


def unpack(data):
    if data.startswith(b'\x7fELF'):
        return data
    if data[:8] != bytes.fromhex('00e94c5a4fff1aac'):
        raise Unsupported('Неизвестный контейнер NBTMediaMainApp')
    import lzokay
    pos, total, parts, checksum = 32, 0, [], None
    while pos < len(data):
        if pos+8 > len(data):
            raise Unsupported('Усечённый заголовок LZO')
        size, compressed = struct.unpack_from('>II', data, pos)
        pos += 8
        if size == 0:
            if pos != len(data):
                raise Unsupported('Лишние данные после конца LZO')
            checksum = compressed
            break
        if not 0 < compressed <= size <= 1024*1024 or pos+compressed > len(data):
            raise Unsupported('Некорректный блок LZO')
        total += size
        if total > 32*1024*1024:
            raise Unsupported('Слишком большой ELF')
        chunk = data[pos:pos+compressed]
        parts.append(chunk if size == compressed else lzokay.decompress(chunk, size))
        if len(parts[-1]) != size:
            raise Unsupported('Размер распакованного блока не совпал')
        pos += compressed
    result = b''.join(parts)
    if checksum is None or zlib.adler32(result) != checksum or len(result) != struct.unpack_from('<I', data, 28)[0]:
        raise Unsupported('Контрольная сумма или размер распакованного ELF не совпали')
    Elf(result)
    return result


def write_plan(records, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'plan.json').write_text(json.dumps(records, ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')
    lines = ['NBT_RAM_PATCH_V2']
    for r in records:
        lines.append(f"{r['module']} {r['va']:x} {r['index']} {r['replacement']} {r['context']}")
    (folder/'plan.txt').write_text('\n'.join(lines)+'\n', encoding='utf-8', newline='\n')
