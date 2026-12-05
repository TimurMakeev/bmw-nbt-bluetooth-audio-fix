"""Portable settings, POSIX cksum and ENET socket selection."""
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE/'.local'


def write_text(path, text):
    Path(path).write_text(text, encoding='utf-8', newline='\n')


@dataclass(frozen=True)
class Settings:
    host: str = '169.254.199.99'
    port: int = 22
    user: str = 'root'
    source_ip: str = ''

    def __post_init__(self):
        ipaddress.IPv4Address(self.host)
        if self.source_ip:
            ipaddress.IPv4Address(self.source_ip)
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError('Порт должен быть числом от 1 до 65535')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}', self.user):
            raise ValueError('Недопустимое имя пользователя SSH')

    @classmethod
    def load(cls, path=None):
        path = Path(path) if path is not None else DATA/'config.json'
        if not path.exists():
            return cls()
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict) or set(value)-set(cls.__dataclass_fields__):
            raise ValueError('В config.json есть неизвестные поля; пароли в нём не допускаются')
        return cls(**value)

    def save(self, path=None):
        path = Path(path) if path is not None else DATA/'config.json'
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_text(path, json.dumps(asdict(self), ensure_ascii=False, indent=2)+'\n')


def _crc_table():
    table = []
    for byte in range(256):
        value = byte << 24
        for _ in range(8):
            value = ((value << 1) ^ (0x04c11db7 if value & 0x80000000 else 0)) & 0xffffffff
        table.append(value)
    return tuple(table)


CRC_TABLE = _crc_table()


def crc(data):
    """The two numeric fields of POSIX cksum, including its length suffix."""
    value = 0
    for byte in data:
        value = ((value << 8) ^ CRC_TABLE[(value >> 24) ^ byte]) & 0xffffffff
    size = len(data)
    while size:
        value = ((value << 8) ^ CRC_TABLE[(value >> 24) ^ (size & 255)]) & 0xffffffff
        size >>= 8
    return [str(value ^ 0xffffffff).encode('ascii'), str(len(data)).encode('ascii')]


def windows_adapters(text):
    """Parse PowerShell JSON independently of the OS display language."""
    rows = json.loads(text.lstrip('\ufeff') or '[]')
    if isinstance(rows, dict):
        rows = [rows]
    found = []
    for row in rows:
        ip = str(ipaddress.IPv4Address(row['IPAddress']))
        if ipaddress.IPv4Address(ip).is_link_local:
            found.append((str(row['InterfaceAlias']), ip))
    return sorted(set(found))


def adapters():
    if sys.platform == 'darwin':
        # Reuse the proven macOS hardware-port identification, without its
        # former single-interface restriction. The socket binds to that NIC.
        ports = subprocess.run(['/usr/sbin/networksetup', '-listallhardwareports'],
                               capture_output=True, text=True, check=True, timeout=10).stdout
        labels = {dev: label for label, dev in re.findall(r'^Hardware Port: (.+)\nDevice: (\S+)', ports, re.M)}
        config = subprocess.run(['/sbin/ifconfig', '-a'], capture_output=True,
                                text=True, check=True, timeout=10).stdout
        found = []
        for block in re.split(r'\n(?=\S)', config):
            interface = block.partition(':')[0]
            label = labels.get(interface, '').lower()
            addr = re.search(r'^\s*inet (169\.254\.\d+\.\d+)\b', block, re.M)
            wired = ('ethernet' in label or 'lan' in label) and not ('wireless' in label or 'wlan' in label)
            if addr and wired and re.search(r'^\s*status: active\s*$', block, re.M):
                found.append((interface, addr[1]))
        return sorted(set(found))
    if sys.platform == 'win32':
        command = ("[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); "
                   "@(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | "
                   "Where-Object { $_.AddressState -eq 'Preferred' -and $_.IPAddress -like '169.254.*' } | "
                   "Select-Object InterfaceAlias,IPAddress) | ConvertTo-Json -Compress")
        executable = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')
        result = subprocess.run([executable, '-NoProfile', '-NonInteractive', '-Command', command],
                                capture_output=True, text=True, encoding='utf-8', check=True, timeout=15)
        return windows_adapters(result.stdout.strip())
    return []


def connection_socket(settings, timeout=6):
    interface, source = '', settings.source_ip
    if ipaddress.IPv4Address(settings.host).is_link_local or source:
        # Explicit source still works if enumeration is unavailable.
        try:
            candidates = adapters()
        except (OSError, ValueError, subprocess.SubprocessError):
            if not source:
                raise RuntimeError('Не удалось определить ENET. Задайте локальный IP через config --source-ip.')
            candidates = []
        if source:
            matches = [item for item in candidates if item[1] == source]
            if len(matches) == 1:
                interface = matches[0][0]
        elif len(candidates) == 1:
            interface, source = candidates[0]
        elif len(candidates) > 1:
            raise RuntimeError('Найдено несколько ENET-адресов. Выберите свой через config --source-ip.')
        elif sys.platform in ('darwin', 'win32'):
            raise RuntimeError('Активный ENET не найден. Подключите кабель или задайте локальный IP через config --source-ip.')
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        if interface and sys.platform == 'darwin':
            sock.setsockopt(socket.IPPROTO_IP, 25, socket.if_nametoindex(interface))
        if source:
            sock.bind((source, 0))
        sock.connect((settings.host, settings.port))
        return sock, source or sock.getsockname()[0]
    except BaseException:
        sock.close()
        raise
