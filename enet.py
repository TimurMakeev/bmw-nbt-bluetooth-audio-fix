"""Source-bound BMW ENET discovery and original NBT diagnostics. No shell or SDK."""
import hashlib
import ipaddress
import json
import re
import select
import socket
import struct
import time
from contextlib import ExitStack
from dataclasses import dataclass, replace

import host
import private_access

IDENT_PORT = 6811
DIAG_PORT = 6801
HEADER = struct.Struct('!IH')
SCAN_WINDOW = 1.2
REQUEST_TIMEOUT = 10
SSH_WAIT = 15


@dataclass(frozen=True)
class Vehicle:
    adapter: host.Adapter
    gateway: str
    vin: str = ''

    def label(self):
        vin = '…'+self.vin[-7:] if self.vin else 'не указан'
        return f'VIN {vin}   шлюз {self.gateway}   {self.adapter.name} ({self.adapter.ip})'


def identify_reply(data):
    if len(data) > 2048 or len(data) < 15 or HEADER.unpack_from(data) != (len(data)-6, 0x11):
        return None
    if not re.match(rb'DIAGADR[0-9A-Fa-f]{2}', data[6:]):
        return None
    vin = re.search(rb'BMWVIN([0-9A-HJ-NPR-Z]{17})', data[15:])
    return vin[1].decode('ascii') if vin else ''


def scan(settings):
    interfaces = [a for a in host.wired_interfaces() if not settings.source_ip or a.ip == settings.source_ip]
    if not interfaces:
        raise RuntimeError('Нет активного проводного ENET с IPv4. Проверьте кабель и --source-ip.')
    found = {}
    with ExitStack() as stack:
        sockets = {}
        for adapter in interfaces:
            try:
                sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                adapter.bind(sock)
                sock.setblocking(False)
                sockets[sock] = adapter
            except OSError:
                print(f'{adapter.name}: не удалось привязать сокет ENET.')
        for _ in range(2):
            for sock, adapter in list(sockets.items()):
                try:
                    sock.sendto(HEADER.pack(0, 0x11), (str(adapter.network.broadcast_address), IDENT_PORT))
                except OSError:
                    print(f'{adapter.name}: не удалось отправить запрос ENET.')
                    del sockets[sock]
            if not sockets:
                raise RuntimeError('Сеть ENET недоступна. Проверьте разрешение доступа к локальной сети.')
            end = time.monotonic()+SCAN_WINDOW
            while sockets and (left := end-time.monotonic()) > 0:
                for sock in select.select(list(sockets), [], [], left)[0]:
                    try:
                        data, (ip, port) = sock.recvfrom(65535)
                    except BlockingIOError:
                        continue
                    except OSError:
                        del sockets[sock]
                        continue
                    adapter = sockets[sock]
                    vin = identify_reply(data)
                    if port != IDENT_PORT or vin is None or not valid_peer(ip, adapter):
                        continue
                    previous = found.get((adapter, ip))
                    if previous and previous.vin and vin and previous.vin != vin:
                        raise RuntimeError('Два VIN у одного шлюза. Проверьте подключение ENET.')
                    if vin or not previous:
                        found[adapter, ip] = Vehicle(adapter, ip, vin)
    return sorted(found.values(), key=lambda v: (v.adapter.name, v.gateway, v.vin))


def valid_peer(ip, adapter):
    address = ipaddress.IPv4Address(ip)
    net = adapter.network
    return (address in net and address not in (net.network_address, net.broadcast_address)
            and not address.is_multicast and not address.is_unspecified and ip != adapter.ip)


def choose(vehicles, confirm=False):
    if not vehicles:
        raise RuntimeError('Шлюз ENET не ответил. Проверьте питание автомобиля и кабель.')
    if len(vehicles) == 1 and not confirm:
        return vehicles[0]
    for i, vehicle in enumerate(vehicles, 1):
        print(f'  {i}. {vehicle.label()}')
    print('Подключение проверит состояние патча и при необходимости откроет SSH.')
    prompt = 'Enter — подключиться' if len(vehicles) == 1 else 'Номер автомобиля и Enter'
    while True:
        value = input(prompt+' · 0 — назад: ').strip().lower()
        if value in ('0', 'q'):
            return None
        if not value and len(vehicles) == 1:
            return vehicles[0]
        if value in {str(i) for i in range(1, len(vehicles)+1)}:
            return vehicles[int(value)-1]
        print('Введите номер из списка.')


def tcp(adapter, ip, port, timeout):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        adapter.bind(sock)
        sock.connect((ip, port))
        return sock
    except BaseException:
        sock.close()
        raise


def remaining(deadline):
    left = deadline-time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


class Diagnostic:
    def __init__(self, sock):
        self.sock = sock
        self.deadline = time.monotonic()+35

    def read(self, size, deadline):
        buf = bytearray()
        while len(buf) < size:
            self.sock.settimeout(remaining(deadline))
            piece = self.sock.recv(size-len(buf))
            if not piece:
                raise ConnectionError('ENET')
            buf.extend(piece)
        return bytes(buf)

    def request(self, request):
        deadline = min(self.deadline, time.monotonic()+REQUEST_TIMEOUT)
        self.sock.settimeout(remaining(deadline))
        self.sock.sendall(HEADER.pack(len(request)+2, 1)+b'\xf4\x63'+request)
        echo = {0x31: 4, 0x22: 3}.get(request[0], 2)
        expected = bytes([request[0]+0x40])+request[1:echo]
        while True:
            size, kind = HEADER.unpack(self.read(6, deadline))
            if size > 65536:
                raise RuntimeError('Недопустимый размер ответа HSFZ.')
            body = self.read(size, deadline)
            if kind == 0x12:
                self.sock.settimeout(remaining(deadline))
                self.sock.sendall(HEADER.pack(2, 0x13)+b'\x00\xf4')
            elif kind == 0x40:
                details = (f' Ожидаемый адрес: 0x{body[0]:02X}, полученный: 0x{body[1]:02X}.'
                           if len(body) == 2 else '')
                raise RuntimeError('Шлюз ENET отклонил логический адрес диагностического тестера '
                                   '(HSFZ 0x0040).'+details)
            elif kind >= 0x40:
                raise RuntimeError(f'Шлюз отклонил запрос HSFZ (0x{kind:04X}).')
            elif kind == 1 and body.startswith(b'\x63\xf4'):
                uds = body[2:]
                if uds.startswith(expected):
                    return uds
                if len(uds) >= 3 and uds[:2] == bytes([0x7f, request[0]]) and uds[2] != 0x78:
                    raise RuntimeError(f'NBT отклонила запрос (NRC 0x{uds[2]:02X}).')

    def require_nbt(self):
        data = self.request(bytes.fromhex('22 f1 01'))[3:]
        record = rb'[\x01\x05\x06\x08\x0d]\x00\x00.{5}'
        pair = re.search(record*2, data, re.S)
        if pair:
            loaders = {int.from_bytes(data[i+1:i+5], 'big')
                       for i in range(pair.start(), len(data)-7, 8) if data[i] == 6}
            if 0x1ffd in loaders:
                raise RuntimeError('NBT EVO не поддерживается аудиопатчем. Подключение остановлено.')
            if loaders == {0x1275}:
                return
        raise RuntimeError('Неизвестный или неоднозначный тип ГУ (BTLD). Требуется обычная NBT.')

    def head_ip(self):
        data = self.request(bytes.fromhex('22 17 2a'))
        if len(data) < 8 or data[3]:
            raise RuntimeError('NBT не сообщила IPv4.')
        return socket.inet_ntoa(data[4:8])

    def activate(self):
        access = read_access()
        for _ in range(3):
            self.require_nbt()
        self.request(bytes.fromhex('10 03'))
        challenge = self.request(bytes.fromhex('31 01 fd 2e ff ff ff ff'))
        if len(challenge) < 12:
            raise RuntimeError('Неполный ответ NBT на запрос доступа.')
        self.request(access_response(challenge[-8:], *access))
        self.request(bytes.fromhex('31 01 fd ac'))


def read_access():
    raw = private_access.load(private_access.ENET)
    try:
        values = json.loads(raw)
        if (isinstance(values, list) and len(values) == 2 and
                all(isinstance(v, str) and re.fullmatch('[0-9A-Fa-f]{1,256}', v) for v in values)):
            exponent, modulus = (int(v, 16) for v in values)
            if exponent > 0 and modulus.bit_length() == 1024:
                return exponent, modulus
    except ValueError:
        pass
    raise RuntimeError('SSH закрыт. Встроенные данные активации NBT повреждены.')


def access_response(seed, exponent, modulus):
    digest = hashlib.md5(bytes.fromhex('ff ff ff ff 00 00 12 75')+seed, usedforsecurity=False).digest()
    result = pow(int.from_bytes(digest, 'little'), exponent, modulus).to_bytes(128, 'big')
    return bytes.fromhex('31 01 fd 2f 00 00 00 20')+b''.join(result[i:i+4] for i in range(124, -1, -4))


def open_ssh(settings, vehicle):
    adapter = vehicle.adapter
    print(f'Шлюз ENET {vehicle.gateway} · {adapter.name} ({adapter.ip})', flush=True)
    phase = 'Подключение к шлюзу'
    try:
        with tcp(adapter, vehicle.gateway, DIAG_PORT, 5) as sock:
            phase = 'Диагностика ГУ'
            diag = Diagnostic(sock)
            diag.require_nbt()
            ip = diag.head_ip()
            if not valid_peer(ip, adapter) or ip == vehicle.gateway:
                raise RuntimeError('Некорректный адрес ГУ или он вне выбранной сети ENET.')
            if settings.host != 'auto' and ip != settings.host:
                raise RuntimeError('Адрес найденной NBT не совпал с --host. Проверьте выбранный автомобиль.')
            target = replace(settings, host=ip, source_ip=adapter.ip)
            print(f'Обычная NBT · IP {ip} · проверяю SSH…', flush=True)
            phase = 'Проверка SSH'
            try:
                return target, tcp(adapter, ip, settings.port, 4), None
            except ConnectionRefusedError:
                if settings.port != 22:
                    raise RuntimeError('Нестандартный порт SSH закрыт. Активация работает только для порта 22.') from None
            print('Порт SSH закрыт. Запрашиваю открытие на NBT…', flush=True)
            phase = 'Активация SSH'
            try:
                diag.activate()
            except RuntimeError as exc:
                raise RuntimeError(f'Активация SSH не выполнена. {exc}') from None
        print('NBT приняла команду. Вход по SSH ещё не подтверждён.', flush=True)
        phase = 'Ожидание SSH после активации'
        deadline = time.monotonic()+SSH_WAIT
        while True:
            try:
                return target, tcp(adapter, ip, settings.port, min(1, remaining(deadline))), deadline
            except (ConnectionRefusedError, TimeoutError):
                time.sleep(min(.3, remaining(deadline)))
    except TimeoutError:
        raise RuntimeError(f'{phase} — тайм-аут. Проверьте подключение ENET.') from None
    except OSError:
        raise RuntimeError(f'{phase} — связь по ENET прервана. Проверьте кабель и маршрут.') from None
