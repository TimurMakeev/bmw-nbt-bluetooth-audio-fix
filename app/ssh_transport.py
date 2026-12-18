"""Binary-safe SSH on Windows/macOS. No local ssh, shell, SFTP or Unix sockets."""
import base64
import getpass
import hashlib
import ipaddress
import json
import logging
import os
import socket
import subprocess
import tempfile
import threading
import time
import warnings
from pathlib import Path

import enet
import private_access
from host import DATA, Settings, confirm, connection_socket, write_text


class SessionLost(RuntimeError):
    """The SSH channel cannot confirm the command outcome."""


def fingerprint(key):
    return 'SHA256:'+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode('ascii').rstrip('=')


def ssh_password(settings, vehicle):
    """Use the bundled credential only for a diagnosed NBT root login."""
    if vehicle is not None and settings.user == 'root' and settings.port == 22:
        data = private_access.load(private_access.SSH)
        try:
            value = data.decode('utf-8')
        except UnicodeError:
            raise RuntimeError('Некорректная кодировка пароля SSH.') from None
        if not 0 < len(value) <= 1024 or any(c in value for c in '\0\r\n'):
            raise RuntimeError('Некорректный встроенный пароль SSH.')
        return value
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        try:
            return getpass.getpass('Пароль SSH (не сохраняется): ')
        except getpass.GetPassWarning as exc:
            raise RuntimeError('Для скрытого ввода пароля нужен интерактивный терминал') from exc


class Connection:
    def __init__(self, folder, settings=None, known=None):
        self.folder = Path(folder)
        self.settings = settings or Settings.load()
        self.known = Path(known) if known is not None else DATA/'known_hosts'
        self.transport = None
        self.identity = None
        self.vehicle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def connect(self, first_use=False, vehicle=None):
        self.close()
        try:
            import paramiko
        except ImportError as exc:
            raise RuntimeError('Не установлен Paramiko. Запустите python bootstrap.py.') from exc
        s = self.settings
        # Loopback is for the isolated transport tests. Even a configured
        # vehicle IP must match the head unit identified by the selected ZGW.
        if vehicle is None and (s.host == 'auto' or not ipaddress.IPv4Address(s.host).is_loopback):
            vehicle = enet.choose(enet.scan(s))
            if vehicle is None:
                raise RuntimeError('Выбор автомобиля отменён.')
        keys = paramiko.HostKeys(str(self.known)) if self.known.is_file() else paramiko.HostKeys()
        sock = None
        password = None
        try:
            if vehicle:
                s, sock, deadline = enet.open_ssh(s, vehicle)
                local_ip = s.source_ip
            else:
                sock, local_ip = connection_socket(s)
                deadline = None
            key_name = s.host if s.port == 22 else f'[{s.host}]:{s.port}'
            self.transport = paramiko.Transport(sock)
            # Keep remote banners and library tracebacks out of the terminal/logs.
            logger = logging.getLogger('nbt.ssh')
            logger.propagate = False
            if not logger.handlers:
                logger.addHandler(logging.NullHandler())
            self.transport.set_log_channel(logger.name)
            handshake = min(10, enet.remaining(deadline)) if deadline else 10
            self.transport.banner_timeout = min(8, handshake)
            self.transport.handshake_timeout = handshake
            self.transport.auth_timeout = 15
            self.transport.start_client(timeout=handshake)
            key = self.transport.get_remote_server_key()
            if self.identity and self.identity['host_key'] != fingerprint(key):
                raise RuntimeError('Ключ SSH изменился после переподключения. Вход запрещён.')
            existing = keys.lookup(key_name)
            new_key = existing is None
            if existing is not None and not keys.check(key_name, key):
                raise RuntimeError('Ключ SSH изменился. Подключение отклонено; сохранённый ключ не заменён.')
            if new_key:
                if not first_use:
                    raise RuntimeError('Ключ NBT ещё не сохранён. Сначала выполните pair.')
                print(f'Новый ключ {s.host}:{s.port}: {fingerprint(key)}')
                if not confirm('Проверьте отпечаток своей NBT. Сохранить этот ключ SSH?'):
                    raise RuntimeError('Ключ не принят. Подключение отменено.')
            print(f'SSH {s.user}@{s.host}:{s.port}; локальный IP {local_ip}', flush=True)
            # Never read a local credential before trust has been established.
            password = ssh_password(s, vehicle)
            self.transport.auth_password(s.user, password, fallback=True)
            password = None
            if not self.transport.is_authenticated():
                raise RuntimeError('Аутентификация SSH не завершена')
            self.transport.set_keepalive(5)
            if self.call('uname -s').stdout.strip() != b'QNX':
                raise RuntimeError('SSH-сервер не определился как QNX; операции NBT запрещены')
            if new_key:
                self.known.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                # Reload before saving so unrelated paired hosts are retained.
                if self.known.is_file():
                    keys.load(str(self.known))
                    if keys.lookup(key_name) and not keys.check(key_name, key):
                        raise RuntimeError('Сохранённый ключ изменился во время подключения')
                keys.add(key_name, key.get_name(), key)
                fd, temporary = tempfile.mkstemp(prefix='known-', dir=self.known.parent)
                os.close(fd)
                try:
                    keys.save(temporary)
                    os.replace(temporary, self.known)
                finally:
                    Path(temporary).unlink(missing_ok=True)
            self.vehicle = vehicle
            print('Вход по SSH подтверждён. Система QNX.', flush=True)
            self.identity = dict(host=s.host, port=s.port, host_key=fingerprint(key))
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_text(self.folder/'connection.json', json.dumps(self.identity, indent=2)+'\n')
        except (paramiko.SSHException, EOFError, OSError) as exc:
            self.close()
            if sock is not None:
                sock.close()
            if isinstance(exc, paramiko.AuthenticationException):
                if 'timeout' in str(exc).lower():
                    raise RuntimeError('Истекло время авторизации SSH.') from None
                raise RuntimeError('Вход по SSH отклонён. Проверьте пользователя и пароль.') from None
            if isinstance(exc, OSError) and not isinstance(exc, (TimeoutError, ConnectionError)):
                raise
            raise RuntimeError('Соединение SSH прервано или истекло время согласования. Вход не подтверждён.') from None
        except BaseException:
            self.close()
            if sock is not None:
                sock.close()
            raise
        finally:
            password = None

    def reconnect(self):
        """Only re-establish a verified session. Never replay an interrupted command."""
        previous = self.vehicle
        self.close()
        if previous is None:
            raise RuntimeError('Сначала выберите автомобиль.')
        matches = [v for v in enet.scan(self.settings)
                   if v.adapter.name == previous.adapter.name and
                   (v.vin == previous.vin if previous.vin else v.gateway == previous.gateway)]
        if len(matches) != 1:
            raise RuntimeError('Автомобиль не найден однозначно. Повторите поиск после запуска NBT.')
        self.connect(vehicle=matches[0])

    def call(self, cmd, data=None, timeout=30, check=True):
        if self.transport is None or not self.transport.is_authenticated():
            raise SessionLost('Нет открытого SSH-подключения')
        import paramiko
        deadline = time.monotonic()+timeout
        try:
            channel = self.transport.open_session(timeout=timeout)
        except (paramiko.SSHException, EOFError, OSError):
            raise SessionLost('Связь SSH потеряна. Подключитесь снова и проверьте состояние патча.') from None
        # Paramiko's exec request waits on an Event without a timeout. Closing
        # the channel also bounds a server that never acknowledges that request.
        def close_channel():
            try:
                channel.close()
            except (OSError, EOFError, paramiko.SSHException):
                pass
        watchdog = threading.Timer(max(0, deadline-time.monotonic()), close_channel)
        watchdog.daemon = True
        watchdog.start()
        stdout, stderr = bytearray(), bytearray()
        payload = memoryview(data or b'')
        offset, eof_sent = 0, False
        try:
            channel.settimeout(timeout)
            channel.exec_command(cmd)
            channel.settimeout(0.1)
            while True:
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(cmd, timeout, output=bytes(stdout), stderr=bytes(stderr))
                activity = False
                if offset < len(payload) and channel.send_ready():
                    try:
                        count = channel.send(payload[offset:offset+32768])
                        if count == 0:
                            raise RuntimeError('SSH-канал закрылся во время передачи')
                        offset += count
                        activity = True
                    except socket.timeout:
                        pass
                if offset == len(payload) and not eof_sent:
                    channel.shutdown_write()
                    eof_sent = True
                if channel.recv_ready():
                    stdout.extend(channel.recv(65536)); activity = True
                if channel.recv_stderr_ready():
                    stderr.extend(channel.recv_stderr(65536)); activity = True
                if len(stdout)+len(stderr) > 128*1024*1024:
                    raise RuntimeError('Ответ SSH превышает 128 MiB; чтение остановлено')
                if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                    code = channel.recv_exit_status()
                    if code == -1:
                        if time.monotonic() >= deadline:
                            raise subprocess.TimeoutExpired(cmd, timeout, output=bytes(stdout), stderr=bytes(stderr))
                        raise SessionLost('SSH закрылся без подтверждённого кода завершения команды')
                    result = subprocess.CompletedProcess(cmd, code, bytes(stdout), bytes(stderr))
                    if check and code:
                        raise RuntimeError(f'SSH, код {code}: '+result.stderr.decode('utf-8', errors='replace').strip())
                    return result
                if not activity:
                    time.sleep(0.01)
        except (paramiko.SSHException, EOFError, ConnectionError) as exc:
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(cmd, timeout, output=bytes(stdout), stderr=bytes(stderr)) from exc
            raise SessionLost('SSH-канал прерван. Проверьте состояние перед повтором команды.') from None
        finally:
            watchdog.cancel()
            close_channel()

    def close(self):
        if self.transport is not None:
            self.transport.close()
            self.transport = None
