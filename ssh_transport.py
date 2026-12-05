"""Binary-safe SSH on Windows/macOS. No local ssh, shell, SFTP or Unix sockets."""
import base64
import getpass
import hashlib
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import warnings
from pathlib import Path

from host import DATA, Settings, connection_socket, write_text


def fingerprint(key):
    return 'SHA256:'+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode('ascii').rstrip('=')


class Connection:
    def __init__(self, folder, settings=None, known=None):
        self.folder = Path(folder)
        self.settings = settings or Settings.load()
        self.known = Path(known) if known is not None else DATA/'known_hosts'
        self.transport = None
        self.identity = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def connect(self, first_use=False):
        try:
            import paramiko
        except ImportError as exc:
            raise RuntimeError('Не установлен Paramiko. Запустите python bootstrap.py.') from exc
        s = self.settings
        key_name = s.host if s.port == 22 else f'[{s.host}]:{s.port}'
        keys = paramiko.HostKeys(str(self.known)) if self.known.is_file() else paramiko.HostKeys()
        sock = None
        password = None
        try:
            sock, local_ip = connection_socket(s)
            self.transport = paramiko.Transport(sock)
            self.transport.banner_timeout = 8
            self.transport.auth_timeout = 15
            self.transport.start_client(timeout=10)
            key = self.transport.get_remote_server_key()
            existing = keys.lookup(key_name)
            new_key = existing is None
            if existing is not None and not keys.check(key_name, key):
                raise RuntimeError('Ключ SSH изменился. Подключение отклонено; сохранённый ключ не заменён.')
            if new_key:
                if not first_use:
                    raise RuntimeError('Ключ NBT ещё не сохранён. Сначала выполните pair.')
                print(f'Новый ключ {s.host}:{s.port}: {fingerprint(key)}')
                if input('Проверьте отпечаток ключа своей NBT. Сохранить? Введите yes: ').strip().lower() != 'yes':
                    raise RuntimeError('Ключ не принят. Подключение отменено.')
            print(f'SSH {s.user}@{s.host}:{s.port}; локальный IP {local_ip}', flush=True)
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                try:
                    password = getpass.getpass('Пароль SSH (не сохраняется): ')
                except getpass.GetPassWarning as exc:
                    raise RuntimeError('Для скрытого ввода пароля нужен интерактивный терминал') from exc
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
            self.identity = dict(host=s.host, port=s.port, host_key=fingerprint(key))
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_text(self.folder/'connection.json', json.dumps(self.identity, indent=2)+'\n')
        except (paramiko.SSHException, EOFError) as exc:
            self.close()
            if sock is not None:
                sock.close()
            raise RuntimeError('Ошибка SSH: '+str(exc)) from exc
        except BaseException:
            self.close()
            if sock is not None:
                sock.close()
            raise
        finally:
            password = None

    def call(self, cmd, data=None, timeout=30, check=True):
        if self.transport is None or not self.transport.is_authenticated():
            raise RuntimeError('Нет открытого SSH-подключения')
        import paramiko
        deadline = time.monotonic()+timeout
        channel = self.transport.open_session(timeout=timeout)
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
                        raise RuntimeError('SSH закрылся без подтверждённого кода завершения команды')
                    result = subprocess.CompletedProcess(cmd, code, bytes(stdout), bytes(stderr))
                    if check and code:
                        raise RuntimeError(f'SSH, код {code}: '+result.stderr.decode('utf-8', errors='replace').strip())
                    return result
                if not activity:
                    time.sleep(0.01)
        except (paramiko.SSHException, EOFError) as exc:
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(cmd, timeout, output=bytes(stdout), stderr=bytes(stderr)) from exc
            raise RuntimeError('SSH-канал прерван: '+str(exc)) from exc
        finally:
            watchdog.cancel()
            close_channel()

    def close(self):
        if self.transport is not None:
            self.transport.close()
            self.transport = None
