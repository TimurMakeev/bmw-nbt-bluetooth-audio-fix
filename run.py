#!/usr/bin/env python3
"""Persistent, reversible NBT RAM test; run only with the car parked."""
import argparse
import hashlib
import json
import os
import re
import shlex
import signal
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from prepare import Unsupported, audio_plan, timer_plan, unpack, write_plan

HERE = Path(__file__).resolve().parent
DATA = HERE/'.local'
TARGET = 'root@169.254.199.99'
KNOWN = DATA/'known_hosts'
PYTHON = Path(sys.executable)
REMOTE_FILES = {
    'libNmeAvrcp.so': '/opt/mm/lib/cinemo/libNmeAvrcp.so',
    'NBTMediaMainApp': '/opt/mm/bin/NBTMediaMainApp',
}


def crc(data):
    return subprocess.run(['cksum'], input=data, capture_output=True, check=True).stdout.split()[:2]


def packet_counts(path):
    counts = {}
    if not path.exists():
        return counts
    with path.open('rb') as f:
        while header := f.read(13):
            if len(header) != 13:
                break
            size, sec, usec, kind = struct.unpack('>IIIB', header)
            if not 9 <= size <= 1024*1024 or len(f.read(size-9)) != size-9:
                break
            counts[str(kind)] = counts.get(str(kind), 0)+1
    return counts


class Session:
    def __init__(self, socket, folder):
        self.folder = folder
        self.remote = '/fs/ram3/nbt-ram-'+folder.name
        self.base = ['ssh', '-T', '-S', str(socket), '-o', 'ConnectTimeout=6',
                     '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2',
                     '-o', 'StrictHostKeyChecking=yes', '-o', 'UpdateHostKeys=no',
                     '-o', f'UserKnownHostsFile="{KNOWN}"', '-o', 'GlobalKnownHostsFile=/dev/null',
                     '-o', 'ForwardAgent=no', '-o', 'ClearAllForwardings=yes',
                     '-o', 'HostKeyAlgorithms=+ssh-rsa',
                     '-o', 'KexAlgorithms=+diffie-hellman-group14-sha1,diffie-hellman-group1-sha1',
                     '-o', 'Ciphers=+aes128-cbc', '-o', 'PreferredAuthentications=password,keyboard-interactive',
                     '-o', 'PubkeyAuthentication=no', '-o', 'NumberOfPasswordPrompts=1']
        self.ssh = self.base+['-o', 'BatchMode=yes', '-o', 'ProxyCommand=false']

    def connect(self, first_use=False):
        from enet_transport import cable
        link=cable()
        transport=[]
        if link:
            print('SSH через ENET: '+link[0]+' '+link[1],flush=True)
            transport=['-o','ProxyCommand='+shlex.join([str(PYTHON),str(HERE/'enet_transport.py'),*link])]
        options = ['-o', 'StrictHostKeyChecking=ask'] if first_use else []
        subprocess.run(['ssh']+options+self.base[1:]+transport+['-M', '-N', '-f', TARGET], check=True, timeout=60)

    def call(self, cmd, data=None, timeout=30, check=True):
        r = subprocess.run(self.ssh+[TARGET, cmd], input=data, capture_output=True, timeout=timeout)
        if check and r.returncode:
            raise RuntimeError(f'SSH, код {r.returncode}: {r.stderr.decode(errors="replace").strip()}')
        return r

    def pull(self, name):
        path = REMOTE_FILES[name]
        if name == 'NBTMediaMainApp':
            listing = self.call('pidin arguments').stdout.decode(errors='replace')
            candidates = set(re.findall(r'(?<!\S)(/[^\s]+/NBTMediaMainApp)(?=\s|$)', listing))
            if len(candidates) == 1:
                path = candidates.pop()
            elif len(candidates) > 1:
                raise RuntimeError('Найдено несколько путей NBTMediaMainApp')
        q = shlex.quote(path)
        r = self.call(f'test -r {q} && cksum < {q} && cat {q}')
        header, separator, data = r.stdout.partition(b'\n')
        if not separator or header.split()[:2] != crc(data) or not data:
            raise RuntimeError(f'Ошибка контрольной суммы {name}')
        (self.folder/name).write_bytes(data)
        with (self.folder/'download-origins.txt').open('a') as f:
            f.write(name+'\t'+path+'\t'+hashlib.sha256(data).hexdigest()+'\n')
        return data

    def upload(self, path, name):
        data = Path(path).read_bytes()
        q = shlex.quote(self.remote+'/'+name)
        self.call(f'umask 077; cat > {q} && chmod 700 {q}', data)
        if self.call(f'cksum < {q}').stdout.split()[:2] != crc(data):
            raise RuntimeError(f'Повреждена передача {name}')

    def log(self, name, cmd):
        r = self.call(cmd, check=False)
        (self.folder/name).write_bytes(r.stdout+r.stderr)

    def close(self):
        subprocess.run(self.base+['-O', 'exit', TARGET], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10)


def trace_capture(session, folder, phase):
    """One minute of raw status collection; this never stops the patch."""
    command = shlex.quote(session.remote+'/status_trace')+' 60'
    logpath = folder/(phase+'-status.log')
    print(('БАЗОВЫЙ ПРОГОН' if phase=='baseline' else 'ЗАПИСЬ С ПАТЧЕМ')+
          ': запусти голосовое длиннее 30 секунд. Запись — 60 секунд.', flush=True)
    try:
        r = session.call(command, timeout=70, check=False)
        logpath.write_bytes(r.stdout+r.stderr)
        if r.returncode:
            raise RuntimeError('Сбор статусов завершился с ошибкой: '+str(logpath))
    except subprocess.TimeoutExpired as e:
        logpath.write_bytes((e.stdout or b'')+(e.stderr or b''))
        raise


def patch_log(session, folder, remote):
    r = session.call('cat '+shlex.quote(remote+'/patch.log'), check=False)
    (folder/'patch.log').write_bytes(r.stdout+r.stderr)
    return r.stdout.decode(errors='replace')


def start_patch(session, folder):
    command = (shlex.quote(session.remote+'/ram_patch')+' --start '+
               shlex.quote(session.remote+'/plan.txt')+' '+shlex.quote(session.remote+'/patch.log'))
    # Save before sending: a lost SSH reply need not mean no patch was applied.
    (DATA/'active-session.json').write_text(json.dumps(dict(folder=str(folder),remote=session.remote),indent=2)+'\n')
    session.call(command)
    end=time.monotonic()+30
    while time.monotonic()<end:
        log=patch_log(session,folder,session.remote)
        if 'PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK' in log:
            print('\nПАТЧ АКТИВЕН БЕЗ ОГРАНИЧЕНИЯ ВРЕМЕНИ.\n'
                  'Переключи радио → Bluetooth. Завершение записи и отключение Mac патч не отменяют.',flush=True)
            return
        if any(s in log for s in ('FAILED','MISMATCH','ANOTHER_TEST','PATCH_REGION_BUSY','ALL_ORIGINAL_BYTES_RESTORED')):
            raise RuntimeError('Патч не запущен штатно; смотри patch.log. Для проверки/отката используй rollback.command.')
        time.sleep(0.5)
    raise RuntimeError('Нет подтверждения запуска. Не запускай второй экземпляр; используй rollback.command.')


def rollback(session, recovery, helper):
    folder=Path(recovery['folder']).resolve()
    if folder.parent!=DATA.resolve() or not (folder/'plan.txt').is_file():
        raise RuntimeError('Не найден проверяемый план последнего запуска')
    remote=recovery['remote']
    if not re.fullmatch(r'/fs/ram3/nbt-ram-test-[a-zA-Z0-9_-]+',remote):
        raise RuntimeError('Неожиданный путь журнала в данных восстановления')
    # Use a fresh helper even after an NBT restart has cleared /fs/ram3.
    session.call('umask 077; mkdir '+shlex.quote(session.remote))
    session.upload(helper,'ram_patch')
    session.upload(folder/'plan.txt','plan.txt')
    r=session.call(shlex.quote(session.remote+'/ram_patch')+' --stop')
    print(r.stdout.decode(errors='replace').strip(),flush=True)
    end=time.monotonic()+35
    while time.monotonic()<end:
        patch_log(session,folder,remote)
        lock=session.call('test -d /fs/ram3/nbt-ram-patch.lock',check=False)
        if lock.returncode==1:
            r=session.call(shlex.quote(session.remote+'/ram_patch')+' --check '+shlex.quote(session.remote+'/plan.txt'),check=False)
            (folder/'rollback-check.log').write_bytes(r.stdout+r.stderr)
            if r.returncode==0 and b'CHECK_OK_NO_CHANGES' in r.stdout:
                (DATA/'active-session.json').unlink(missing_ok=True)
                print('ОТКАТ ПОДТВЕРЖДЁН: исходные байты обоих выбранных участков проверены в памяти.',flush=True)
                return
            raise RuntimeError('Модуль не активен, но исходные байты проверить не удалось; смотри rollback-check.log.')
        if lock.returncode not in (0,1):
            raise RuntimeError('Не удалось проверить состояние отката')
        time.sleep(0.5)
    raise RuntimeError('Откат пока не подтверждён. Сохранены журналы; не запускай второй тест и не удаляй lock.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['both','timer','audio'],default='both')
    p.add_argument('--check-only',action='store_true',help='Проверить без изменения медиапроцессов')
    p.add_argument('--skip-baseline',action='store_true')
    p.add_argument('--capture-iphone',action='store_true',help='Optional pymobiledevice3 HCI capture; not needed to use the patch')
    p.add_argument('--rollback',action='store_true',help='Остановить модуль и проверить исходные байты')
    a=p.parse_args()
    DATA.mkdir(mode=0o700,exist_ok=True)
    if not KNOWN.is_file():raise RuntimeError('Нет сохранённого проверенного ключа SSH NBT')
    helper,probe=HERE/'ram_patch.experimental',HERE/'status_trace.experimental'
    manifest=json.loads((HERE/'payload-sha256.json').read_text())
    for file in (helper,probe):
        if hashlib.sha256(file.read_bytes()).hexdigest()!=manifest[file.name]:
            raise RuntimeError('Контрольная сумма комплекта не совпала: '+file.name)
    recovery=None
    if a.rollback:
        if not (DATA/'active-session.json').is_file():
            raise RuntimeError('Нет active-session.json с планом запуска; автоматический откат без него запрещён')
        recovery=json.loads((DATA/'active-session.json').read_text())
    print('ENET и открытый SSH нужны для запуска/отката; автомобиль должен стоять.\n'
          'Патч меняет только память процессов, без SWFL и автозапуска.',flush=True)
    folder=Path(tempfile.mkdtemp(prefix=datetime.now().strftime('test-%Y%m%d-%H%M%S-'),dir=DATA))
    capture=capturelog=None
    with tempfile.TemporaryDirectory(prefix='nbt-patch-',dir='/tmp') as tmp:
        s=Session(Path(tmp)/'s',folder)
        try:
            s.connect()
            if a.rollback:
                rollback(s,recovery,helper)
                return
            print('Скачиваю фактические бинарники и проверяю код…',flush=True)
            # Keep both originals even if a later structural check refuses this version.
            files={name:s.pull(name) for name in REMOTE_FILES}
            records=[]
            if a.mode in ('timer','both'):
                app=unpack(files['NBTMediaMainApp'])
                (folder/'NBTMediaMainApp.elf').write_bytes(app)
                records.append(timer_plan(app))
            if a.mode in ('audio','both'):records.append(audio_plan(files['libNmeAvrcp.so']))
            write_plan(records,folder)
            s.log('processes-before.txt','pidin arguments')
            s.call('umask 077; mkdir '+shlex.quote(s.remote))
            s.upload(helper,'ram_patch');s.upload(probe,'status_trace');s.upload(folder/'plan.txt','plan.txt')
            (folder/'tested-payload-sha256.json').write_text(json.dumps(manifest,indent=2)+'\n')
            print('Самопроверка записи и отката на отдельном дочернем процессе…',flush=True)
            r=s.call(shlex.quote(s.remote+'/ram_patch')+' --selftest',timeout=40,check=False)
            (folder/'selftest.log').write_bytes(r.stdout+r.stderr)
            if r.returncode or b'SELFTEST_OK' not in r.stdout:
                raise RuntimeError('Самопроверка не пройдена; медиапроцессы не изменялись')
            r=s.call(shlex.quote(s.remote+'/ram_patch')+' --check '+shlex.quote(s.remote+'/plan.txt'),check=False)
            (folder/'live-check.log').write_bytes(r.stdout+r.stderr)
            if r.returncode or b'CHECK_OK_NO_CHANGES' not in r.stdout:
                raise RuntimeError('Код в памяти не совпал; медиапроцессы не изменялись')
            if a.check_only:
                print('Проверки пройдены, изменения медиапроцессов не применялись.');return
            if a.capture_iphone:
                print('Для HCI-записи оставь iPhone по Bluetooth с BMW и подключи кабелем к Mac.',flush=True)
                capturelog=(folder/'iphone-capture.log').open('wb')
                capture=subprocess.Popen([str(PYTHON),'-m','pymobiledevice3','btlogger','capture',str(folder/'iphone.pklg')],
                                         stdin=subprocess.DEVNULL,stdout=capturelog,stderr=subprocess.STDOUT,start_new_session=True)
                time.sleep(3)
                if capture.poll() is not None:
                    print('HCI-захват не запустился. Сохраняю логи NBT; отсутствие iAP Play потребует отдельной записи.',flush=True)
            s.log('slog-before.txt','sloginfo')
            if not a.skip_baseline:
                input('Prepare a voice message longer than 30 seconds. Enter: record the baseline. ')
                trace_capture(s,folder,'baseline')
                s.log('slog-baseline.txt','sloginfo')
            input('Rewind and pause the voice message. Enter: apply the RAM patch. ')
            start_patch(s,folder)
            input('Switch radio -> Bluetooth and prepare the same message. Enter: record with the patch. ')
            trace_capture(s,folder,'patched')
            patch_log(s,folder,s.remote)
            s.log('slog-after.txt','sloginfo');s.log('processes-after.txt','pidin arguments')
            print('Запись завершена. ПАТЧ ОСТАЁТСЯ АКТИВНЫМ. Для отмены запусти rollback.command.',flush=True)
            answer=input('Result: was the full message audible, did it finish, and does normal music still work? ')
            (folder/'observation.txt').write_text(answer+'\n')
        finally:
            if capture:
                if capture.poll() is None:
                    capture.send_signal(signal.SIGINT)
                    try:capture.wait(timeout=6)
                    except subprocess.TimeoutExpired:capture.kill();capture.wait()
                capturelog.close()
                counts=packet_counts(folder/'iphone.pklg')
                (folder/'capture-counts.json').write_text(json.dumps(counts,indent=2)+'\n')
                print('HCI-пакеты: исходящих ACL '+str(counts.get('2',0))+', входящих ACL '+str(counts.get('3',0)),flush=True)
                if not counts.get('2') or not counts.get('3'):
                    print('Полноценный HCI-захват не подтверждён; отсутствие Play по нему утверждать нельзя.',flush=True)
            try:s.close()
            except (OSError,subprocess.SubprocessError):pass
            print('Материалы: '+str(folder),flush=True)


if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:
        sys.exit('Остановлена локальная запись. Уже запущенный патч остаётся активным; для отката используй rollback.command.')
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        sys.exit('Остановлено: '+str(e))
