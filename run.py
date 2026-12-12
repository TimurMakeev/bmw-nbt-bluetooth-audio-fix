#!/usr/bin/env python3
"""Persistent, reversible NBT RAM test; run only with the car parked."""
import argparse
from contextlib import contextmanager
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

from prepare import MissingPlayStateMonitor, audio_plan, timer_plan, unpack, write_plan
from host import DATA, confirm, crc
from ssh_transport import Connection

HERE = Path(__file__).resolve().parent
KNOWN = DATA/'known_hosts'
PYTHON = Path(sys.executable)
REMOTE_FILES = {
    'libNmeAvrcp.so': '/opt/mm/lib/cinemo/libNmeAvrcp.so',
    'NBTMediaMainApp': '/opt/mm/bin/NBTMediaMainApp',
}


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


class Session(Connection):
    def __init__(self, folder, settings=None, known=None):
        super().__init__(folder, settings=settings, known=known)
        self.remote = '/fs/ram3/nbt-ram-'+Path(folder).name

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


@contextmanager
def operation_session(folder, settings, connected=None):
    """Reuse a verified menu connection, with a fresh staging path per operation."""
    if connected is None:
        with Session(folder, settings=settings) as session:
            session.connect()
            yield session
        return
    if not connected.transport or not connected.transport.is_authenticated():
        raise RuntimeError('Связь с NBT потеряна. Подключитесь повторно.')
    old_folder, old_remote = connected.folder, connected.remote
    try:
        connected.folder = folder
        connected.remote = '/fs/ram3/nbt-ram-'+folder.name
        (folder/'connection.json').write_text(json.dumps(connected.identity, indent=2)+'\n', encoding='utf-8')
        yield connected
    finally:
        connected.folder, connected.remote = old_folder, old_remote


def trace_capture(session, folder, phase):
    """One minute of raw status collection; this never stops the patch."""
    command = shlex.quote(session.remote+'/status_trace')+' 60'
    logpath = folder/(phase+'-status.log')
    print(('БАЗОВЫЙ ПРОГОН' if phase=='baseline' else 'ЗАПИСЬ С ПАТЧЕМ')+
          ': запусти голосовое длиннее 30 секунд. Запись — 60 секунд.', flush=True)
    try:
        for attempt in range(3):
            r = session.call(command, timeout=70, check=False)
            logpath.write_bytes(r.stdout+r.stderr)
            if not r.returncode:
                return
            # The Bluetooth control node can disappear briefly when the source changes.
            if (r.returncode != 1 or r.stdout or
                    r.stderr.strip() != b'open avrcp control: No such file or directory'):
                raise RuntimeError('Сбор статусов завершился с ошибкой: '+str(logpath))
            if attempt < 2:
                time.sleep(2)
        raise RuntimeError('Канал диагностики Bluetooth недоступен. Подробности: '+str(logpath))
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
    (DATA/'active-session.json').write_text(json.dumps(dict(folder=str(folder),remote=session.remote,identity=getattr(session,'identity',None)),indent=2)+'\n', encoding='utf-8', newline='\n')
    session.call(command)
    end=time.monotonic()+30
    while time.monotonic()<end:
        log=patch_log(session,folder,session.remote)
        if 'PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK' in log:
            print('\nПАТЧ АКТИВЕН БЕЗ ОГРАНИЧЕНИЯ ВРЕМЕНИ.\n'
                  'Переключи радио → Bluetooth. Завершение записи и отключение компьютера патч не отменяют.',flush=True)
            return
        if any(s in log for s in ('FAILED','MISMATCH','ANOTHER_TEST','PATCH_REGION_BUSY','ALL_ORIGINAL_BYTES_RESTORED')):
            raise RuntimeError('Патч не запущен штатно; смотри patch.log. Для проверки/отката используй python nbt.py rollback.')
        time.sleep(0.5)
    raise RuntimeError('Нет подтверждения запуска. Не запускай второй экземпляр; используй python nbt.py rollback.')


def rollback(session, recovery, helper):
    folder=Path(recovery['folder']).resolve()
    if folder.parent!=DATA.resolve() or not (folder/'plan.txt').is_file():
        raise RuntimeError('Не найден проверяемый план последнего запуска')
    remote=recovery['remote']
    if not re.fullmatch(r'/fs/ram3/nbt-ram-test-[a-zA-Z0-9_-]+',remote):
        raise RuntimeError('Неожиданный путь журнала в данных восстановления')
    if recovery.get('identity') and recovery['identity'] != getattr(session,'identity',None):
        raise RuntimeError('План отката принадлежит другому SSH-устройству; запись запрещена')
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
                print('ОТКАТ ПОДТВЕРЖДЁН. Исходные байты проверены в памяти.',flush=True)
                return
            raise RuntimeError('Модуль не активен, но исходные байты проверить не удалось; смотри rollback-check.log.')
        if lock.returncode not in (0,1):
            raise RuntimeError('Не удалось проверить состояние отката')
        time.sleep(0.5)
    raise RuntimeError('Откат пока не подтверждён. Сохранены журналы; не запускай второй тест и не удаляй lock.')


def record_sound_result(folder):
    passed = confirm('Голосовое слышно до конца, музыка играет и экран реагирует?')
    (folder/'observation.txt').write_text('1\n' if passed else '0\n', encoding='utf-8', newline='\n')
    if not passed:
        print('Тест звука не пройден. Патч остаётся активным. Выберите «Откатить».')


def plan_test(files, folder, mode, check_only):
    records = []
    if mode in ('timer', 'both'):
        app = unpack(files['NBTMediaMainApp'])
        (folder/'NBTMediaMainApp.elf').write_bytes(app)
        try:
            records.append(timer_plan(app))
        except MissingPlayStateMonitor as exc:
            if mode != 'both' or check_only:
                raise
            print(exc)
            audio = audio_plan(files['libNmeAvrcp.so'])
            print('Аудиопатч может сохранить звук Bluetooth на паузе. '
                  'Таймер воспроизведения останется без изменений. '
                  'Автозапуск для этого режима недоступен.')
            if not confirm('Применить только аудиопатч и проверить звук?'):
                print('Тест отменён. Патч не применялся.')
                return []
            return [audio]
    if mode in ('audio', 'both'):
        records.append(audio_plan(files['libNmeAvrcp.so']))
    return records


def audio_check_failure(slog_path):
    message = 'Проверка не нашла подтверждённого совпадения для libNmeAvrcp.so.'
    # Other AVRCP components also report Bluetooth activity after io-nme unloads the DSO.
    if slog_path.is_file():
        for line in reversed(slog_path.read_bytes().splitlines()):
            if not re.search(rb'\bio-nme\b.*\bNmeAvrcp\b', line, re.I):
                continue
            if re.search(rb'\bNmeClassDLL\s+Unload\(NmeAvrcp\)', line, re.I):
                message += (' Последняя запись io-nme о NmeAvrcp в системном журнале сообщает '
                            'о выгрузке модуля. Bluetooth мог оставаться подключённым.')
            break
    return message + ' Патч не применён. Подробности в live-check.log и slog-preflight.txt.'


def check_live_plan(session, folder, interactive):
    command = shlex.quote(session.remote+'/ram_patch')+' --check '+shlex.quote(session.remote+'/plan.txt')
    missing_audio = [
        b'libNmeAvrcp.so: expected one live mapping, found 0',
        b'PREFLIGHT_FAILED_NO_CHANGES',
    ]
    for attempt in range(2):
        result = session.call(command, check=False)
        log = result.stdout + result.stderr
        path = folder/'live-check.log'
        path.write_bytes(log)
        if result.returncode == 0 and b'CHECK_OK_NO_CHANGES' in result.stdout.splitlines():
            return True
        if result.returncode != 2 or result.stderr.splitlines() != missing_audio:
            raise RuntimeError(f'Проверка памяти не пройдена. Подробности: {path}')
        if attempt == 0 and interactive:
            (folder/'live-check-first.log').write_bytes(log)
            print('Проверка не подтвердила наличие libNmeAvrcp.so в памяти. '
                  'Если музыка уже слышна через BMW, оставьте её играть. '
                  'Иначе выберите Bluetooth-аудио на NBT и включите музыку.', flush=True)
            if not confirm('Музыка слышна через BMW? Повторить проверку памяти'):
                print('Тест остановлен до применения патча.')
                return False
            continue
        session.log('slog-preflight.txt', 'sloginfo')
        raise RuntimeError(audio_check_failure(folder/'slog-preflight.txt'))


def main(argv=None, settings=None, connected=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['both','timer','audio'],default='both')
    p.add_argument('--check-only',action='store_true',help='Проверить без изменения медиапроцессов')
    p.add_argument('--skip-baseline',action='store_true')
    p.add_argument('--capture-iphone',action='store_true',help='Optional pymobiledevice3 HCI capture; not needed to use the patch')
    p.add_argument('--rollback',action='store_true',help='Остановить модуль и проверить исходные байты')
    a=p.parse_args(argv)
    DATA.mkdir(mode=0o700,exist_ok=True)
    if not KNOWN.is_file():raise RuntimeError('Нет сохранённого проверенного ключа SSH NBT')
    helper,probe=HERE/'ram_patch.experimental',HERE/'status_trace.experimental'
    manifest=json.loads((HERE/'payload-sha256.json').read_text(encoding='utf-8'))
    for file in (helper,probe):
        if hashlib.sha256(file.read_bytes()).hexdigest()!=manifest[file.name]:
            raise RuntimeError('Контрольная сумма комплекта не совпала: '+file.name)
    recovery=None
    if a.rollback:
        if not (DATA/'active-session.json').is_file():
            raise RuntimeError('Нет active-session.json с планом запуска; автоматический откат без него запрещён')
        recovery=json.loads((DATA/'active-session.json').read_text(encoding='utf-8'))
    print('Для запуска и отката нужен ENET. Автомобиль должен стоять.\n'
          'Патч меняет только память процессов, без SWFL и автозапуска.',flush=True)
    folder=Path(tempfile.mkdtemp(prefix=datetime.now().strftime('test-%Y%m%d-%H%M%S-'),dir=DATA))
    capture=capturelog=None
    with operation_session(folder, settings, connected) as s:
        try:
            if a.rollback:
                rollback(s,recovery,helper)
                return
            print('Скачиваю фактические бинарники и проверяю код…',flush=True)
            # Keep both originals even if a later structural check refuses this version.
            files={name:s.pull(name) for name in REMOTE_FILES}
            records = plan_test(files, folder, a.mode, a.check_only)
            if not records:
                return
            write_plan(records,folder)
            s.log('processes-before.txt','pidin arguments')
            s.call('umask 077; mkdir '+shlex.quote(s.remote))
            s.upload(helper,'ram_patch');s.upload(probe,'status_trace');s.upload(folder/'plan.txt','plan.txt')
            (folder/'tested-payload-sha256.json').write_text(json.dumps(manifest,indent=2)+'\n', encoding='utf-8', newline='\n')
            print('Самопроверка записи и отката на отдельном дочернем процессе…',flush=True)
            r=s.call(shlex.quote(s.remote+'/ram_patch')+' --selftest',timeout=40,check=False)
            (folder/'selftest.log').write_bytes(r.stdout+r.stderr)
            if r.returncode or b'SELFTEST_OK' not in r.stdout:
                raise RuntimeError('Самопроверка не пройдена; медиапроцессы не изменялись')
            if not check_live_plan(s, folder, interactive=not a.check_only):
                return
            if a.check_only:
                print('Проверки пройдены, изменения медиапроцессов не применялись.');return
            if a.capture_iphone:
                print('Для HCI-записи оставь iPhone по Bluetooth с BMW и подключи кабелем к компьютеру.',flush=True)
                capturelog=(folder/'iphone-capture.log').open('wb')
                capture=subprocess.Popen([str(PYTHON),'-m','pymobiledevice3','btlogger','capture',str(folder/'iphone.pklg')],
                                         stdin=subprocess.DEVNULL,stdout=capturelog,stderr=subprocess.STDOUT,start_new_session=True)
                time.sleep(3)
                if capture.poll() is not None:
                    print('HCI-захват не запустился. Сохраняю логи NBT; отсутствие iAP Play потребует отдельной записи.',flush=True)
            s.log('slog-before.txt','sloginfo')
            if not a.skip_baseline:
                input('Подготовь голосовое длиннее 30 секунд. Enter — начать исходную запись. ')
                trace_capture(s,folder,'baseline')
                s.log('slog-baseline.txt','sloginfo')
            input('Верни голосовое в начало и поставь на паузу. Enter — включить патч. ')
            start_patch(s,folder)
            input('Переключи радио → Bluetooth и подготовь то же голосовое. Enter — начать запись с патчем. ')
            try:
                trace_capture(s,folder,'patched')
                patch_log(s,folder,s.remote)
                s.log('slog-after.txt','sloginfo');s.log('processes-after.txt','pidin arguments')
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                print('Запуск патча подтверждён. Последующая диагностика не завершена. '
                      'Результат проверки звука неизвестен.', flush=True)
                reason = str(exc)
                (folder/'diagnostics-after.txt').write_text(reason+'\n', encoding='utf-8')
                print(reason, flush=True)
                return
            print('Запись завершена. ПАТЧ ОСТАЁТСЯ АКТИВНЫМ. Для отмены запусти python nbt.py rollback.',flush=True)
            record_sound_result(folder)
        finally:
            if capture:
                if capture.poll() is None:
                    capture.terminate() if sys.platform == 'win32' else capture.send_signal(signal.SIGINT)
                    try:capture.wait(timeout=6)
                    except subprocess.TimeoutExpired:capture.kill();capture.wait()
                capturelog.close()
                counts=packet_counts(folder/'iphone.pklg')
                (folder/'capture-counts.json').write_text(json.dumps(counts,indent=2)+'\n', encoding='utf-8', newline='\n')
                print('HCI-пакеты: исходящих ACL '+str(counts.get('2',0))+', входящих ACL '+str(counts.get('3',0)),flush=True)
                if not counts.get('2') or not counts.get('3'):
                    print('Полноценный HCI-захват не подтверждён; отсутствие Play по нему утверждать нельзя.',flush=True)
            print('Материалы: '+str(folder),flush=True)


if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:
        sys.exit('Остановлена локальная запись. Уже запущенный патч остаётся активным; для отката используй python nbt.py rollback.')
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        sys.exit('Остановлено: '+str(e))
