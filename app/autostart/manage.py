#!/usr/bin/env python3
"""Prepare/install autostart after an explicit car test; never connects on --help."""
import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE=Path(__file__).resolve().parent
KIT=HERE.parent
sys.path.insert(0,str(KIT))
from run import operation_session, REMOTE_FILES, crc, DATA
from prepare import MissingPlayStateMonitor, audio_plan, timer_plan, unpack, write_plan

P='/var/opt/hmi/data/rw/NbtBtAudioPatch'
D='/var/opt/hmi/data/rw/Plugins/NbtBtAudioPatch'
OWNER='NBT_BT_AUDIO_AUTOSTART_V1\n'
PLUGIN_FILES=('libNbtBtAudioPatch.so','NbtBtAudioPatch.xml','NbtBtAudioPatch_ALL_Texts.zip',
              'NbtBtAudioPatch_ALL_Images.zip','NbtBtAudioPatch.manifest')

def sha(data):return hashlib.sha256(data).hexdigest()
def checksums(files):
    return ''.join(b' '.join(crc(data)).decode()+' '+name+'\n' for name,data in files.items()).encode()

def audit_bundle():
    manifest=json.loads((HERE/'manifest.json').read_text(encoding='utf-8'))
    for name,digest in manifest['files'].items():
        if sha((KIT.parent/name).read_bytes())!=digest:raise ValueError('Комплект изменился после проверки: '+name)
    return manifest

def latest_observation(data):
    # Do not silently skip a failed test in favour of an earlier success.
    return max(data.glob('test-*/observation.txt'), key=lambda p: (p.stat().st_mtime_ns, p.parent.name), default=None)


def sound_confirmed(path):
    # Older sessions stored free-form observations rather than a numeric answer.
    if path is None or not path.is_file():
        return False
    answer = path.read_text(encoding='utf-8').strip().lower()
    return answer not in ('', '0', 'нет', 'no')


def firmware_plan(folder):
    app = unpack((folder/'NBTMediaMainApp').read_bytes())
    audio = audio_plan((folder/'libNmeAvrcp.so').read_bytes())
    try:
        timer = timer_plan(app)
    except MissingPlayStateMonitor:
        return [audio]
    return [timer, audio]


def tested_session(path):
    if path:
        folder=Path(path).expanduser().resolve()
    else:
        active=DATA/'active-session.json'
        if active.is_file():folder=Path(json.loads(active.read_text(encoding='utf-8'))['folder']).resolve()
        else:
            observation=latest_observation(DATA)
            if observation is None:raise ValueError('Архив теста отсутствует. Установка доступна через главное меню.')
            folder=observation.parent
    records=firmware_plan(folder)
    if json.loads((folder/'plan.json').read_text(encoding='utf-8'))!=records:raise ValueError('Проверенный план не совпадает с прошивкой (both или audio)')
    selftest=folder/'selftest.log'
    receipt_path=folder/'runtime-receipt.json'
    if receipt_path.is_file():
        # A repaired helper can be tested/applied in the same car session.
        # Preserve the failed first-run logs; use its explicit later receipt.
        receipt=json.loads(receipt_path.read_text(encoding='utf-8'))
        tested=json.loads((folder/'applied-payload-sha256.json').read_text(encoding='utf-8'))
        name=receipt.get('selftest_log','')
        if not name or Path(name).name!=name or receipt.get('live_apply_log')!='patch.log':
            raise ValueError('Некорректные пути подтверждения автомобильного теста')
        if receipt.get('ram_helper_sha256')!=tested['ram_patch.experimental']:
            raise ValueError('Контрольные суммы подтверждения теста расходятся')
        selftest=folder/name
    else:
        tested=json.loads((folder/'tested-payload-sha256.json').read_text(encoding='utf-8'))
    if tested['ram_patch.experimental']!=sha((KIT/'ram_patch.experimental').read_bytes()):
        raise ValueError('Исполняемый модуль изменился после теста; сначала повтори RAM-тест')
    log=(folder/'patch.log').read_text(encoding='utf-8')
    expected = ['APPLY libNmeAvrcp.so bytes=88 OK']
    if len(records) == 2:
        expected.insert(0, 'APPLY NBTMediaMainApp bytes=1 OK')
    else:
        if not re.fullmatch('[0-9A-HJ-NPR-Z]{7}', (folder/'vehicle-suffix.txt').read_text().strip()):
            raise ValueError('Нет привязки теста к автомобилю')
        if 'CHECK_OK_NO_CHANGES' not in (folder/'live-check.log').read_text().splitlines():
            raise ValueError('Нет проверки исходной памяти аудиомодуля')
    if ([line for line in log.splitlines() if line.startswith('APPLY ')] != expected
            or 'PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK' not in log.splitlines()):
        raise ValueError('Журнал применения не совпадает с планом')
    if 'SELFTEST_OK' not in selftest.read_text(encoding='utf-8'):
        raise ValueError('Архив не содержит успешной самопроверки.')
    if not sound_confirmed(folder/'observation.txt'):
        raise ValueError('Результат теста звука в архиве не подтверждён. Используйте установку в главном меню.')
    return folder,records

def origins(folder):
    result={}
    for line in (folder/'download-origins.txt').read_text(encoding='utf-8').splitlines():
        name,path,digest=line.split('\t')
        if name not in REMOTE_FILES or not re.fullmatch(r'/(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+',path) or '..' in path.split('/'):
            raise ValueError('Недопустимый путь исходного модуля')
        if name in result:raise ValueError('Повтор исходного файла')
        if sha((folder/name).read_bytes())!=digest:raise ValueError('Контрольная сумма сохранённого файла не совпала')
        result[name]=path
    if set(result)!=set(REMOTE_FILES):raise ValueError('Не записаны оба исходных файла')
    return result

def package(folder,records,out,bundle,*,route=None):
    if not records and route is None:
        raise ValueError('Не выбрано ни одного модуля')
    paths=origins(folder) if records else {}
    selected = ('audio+mic' if route else 'audio') if records else 'mic'
    write_plan(records,out)
    runtime={
        'features':(selected+'\n').encode(), 'owner.txt':OWNER.encode(),'ram_patch':(KIT/'ram_patch.experimental').read_bytes(),
        'fs_util':(HERE/'fs_util').read_bytes(),
        'supervisor':(HERE/'supervisor').read_bytes(),'autostart.version':b'2\n',
        'boot.sh':(HERE/'boot.sh').read_bytes(),'plan.txt':(out/'plan.txt').read_bytes(),
        'plan.json':(out/'plan.json').read_bytes(),
        'vehicle.cksum':checksums({paths[n]:(folder/n).read_bytes() for n in paths}) if records else route[1],
        'plugin.manifest.original':(HERE/'NbtBtAudioPatch.manifest').read_bytes(),
        'installation.json':(json.dumps(dict(schema=2,features=selected,bundle=bundle,
             original_sha256={n:sha((folder/n).read_bytes()) for n in paths}),indent=2)+'\n').encode(),
    }
    if route is not None:
        runtime['route_iphone'],runtime['route.cksum']=route
    plugins={n:(HERE/n).read_bytes() for n in PLUGIN_FILES}
    runtime['package.cksum']=checksums({**{P+'/'+n:b for n,b in runtime.items()},**{D+'/'+n:b for n,b in plugins.items()}})
    all_files={**{'runtime/'+n:b for n,b in runtime.items()},**{'plugin/'+n:b for n,b in plugins.items()}}
    all_files['stage.cksum']=checksums(all_files)
    for name,data in all_files.items():
        target=out/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    return all_files,paths

def pull_exact(session,path):
    result=session.call('cksum < '+shlex.quote(path)+' && cat '+shlex.quote(path))
    header,sep,data=result.stdout.partition(b'\n')
    if not sep or header.split()[:2]!=crc(data):raise RuntimeError('Ошибка чтения '+path)
    return data

def upload_bytes(session,out,name,data):
    file=out/('upload-'+name.replace('/','_'));file.write_bytes(data)
    session.upload(file,name)

def start_services(session, has_audio, has_mic):
    session.call(P+'/supervisor --start', timeout=10)
    # Start now even with no phone connected. Do not wait for Bluetooth.
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        state=session.call('cat /fs/ram3/nbt-bt-autostart/state',check=False).stdout.strip()
        if b'REFUSED' in state or b'FAILED' in state:
            raise RuntimeError('Автозапуск записан, служба отклонила запуск. '+state.decode(errors='replace'))
        ready = state in (b'WAITING_FOR_MEDIA', b'WAITING_FOR_STABLE_MEDIA', b'PATCH_SESSION_RUNNING',
                          b'RESTORED_WAITING_FOR_MEDIA') if has_audio else state == b'MIC_ONLY'
        if ready and session.call(P+'/supervisor --status',check=False).returncode == 0:
            if not has_mic or session.call(P+'/route_iphone status',check=False).returncode == 0:
                return
        time.sleep(0.4)
    raise RuntimeError('Автозапуск записан, запуск служб пока не подтверждён.')


def install(session,folder,records,out,bundle,*,route=None,direct=False):
    vehicle_file = folder/'vehicle-suffix.txt'
    if vehicle_file.is_file() or (not direct and len(records) == 1):
        vin = getattr(getattr(session, 'vehicle', None), 'vin', '')
        if not vin or vin[-7:] != vehicle_file.read_text().strip():
            raise RuntimeError('VIN не совпадает с автомобилем, на котором проверен патч')
    identity_path=folder/'connection.json'
    if identity_path.is_file() and json.loads(identity_path.read_text(encoding='utf-8')) != session.identity:
        raise RuntimeError('Материалы теста принадлежат другому SSH-устройству')
    files,paths=package(folder,records,out/'package',bundle,route=route)
    for name,path in paths.items():
        if pull_exact(session,path)!=(folder/name).read_bytes():raise RuntimeError('Версия на NBT изменилась после теста: '+name)
    # Probe-only ELF loading runs in its OWN process, never inside HmiMain3D.
    session.call('umask 077; mkdir '+shlex.quote(session.remote)+' && mkdir '+shlex.quote(session.remote+'/runtime')+' '+shlex.quote(session.remote+'/plugin'))
    for name,data in files.items():upload_bytes(session,out,name,data)
    session.upload(HERE/'loader_check','loader_check')
    command=('LD_LIBRARY_PATH=/opt/hmi/lib:/opt/sys/lib:/lib:/usr/lib '+shlex.quote(session.remote+'/loader_check')+
             ' '+shlex.quote(session.remote+'/plugin/libNbtBtAudioPatch.so'))
    probe=session.call(command,timeout=20,check=False)
    (out/'plugin-load.log').write_bytes(probe.stdout+probe.stderr)
    if probe.returncode or b'PLUGIN_LINKAGE_OK_FACTORY_NOT_TESTED' not in probe.stdout:
        raise RuntimeError('Проверка загрузки плагина не пройдена; постоянные файлы ещё не записывались')
    probe=session.call(shlex.quote(session.remote+'/runtime/supervisor')+' --selftest',timeout=15,check=False)
    (out/'supervisor-selftest.log').write_bytes(probe.stdout+probe.stderr)
    if probe.returncode or b'SUPERVISOR_LOCK_EXEC_SELFTEST_OK' not in probe.stdout:
        raise RuntimeError('Проверка блокировки наблюдателя не пройдена; постоянные файлы не записывались')
    if records:
        probe=session.call(shlex.quote(session.remote+'/runtime/ram_patch')+' --selftest', timeout=30, check=False)
        (out/'helper-selftest.log').write_bytes(probe.stdout+probe.stderr)
        if probe.returncode or b'SELFTEST_OK' not in probe.stdout:
            raise RuntimeError('Самопроверка аудиомодуля не пройдена. Пакет не установлен.')
    session.upload(HERE/'remote_install.sh','install.sh')
    r=session.call('/bin/sh '+shlex.quote(session.remote+'/install.sh')+' '+shlex.quote(session.remote),timeout=60,check=False)
    (out/'install.log').write_bytes(r.stdout+r.stderr)
    if r.returncode or b'INSTALLED_FOR_NEXT_HMI_START' not in r.stdout:
        raise RuntimeError('Установка не подтверждена; журнал сохранён. При частичной установке используй python app/nbt.py autostart disable')
    for name,data in files.items():
        if name.startswith('runtime/'):target=P+'/'+name[len('runtime/'):]
        elif name.startswith('plugin/'):target=D+'/'+name[len('plugin/'):]
        else:continue
        if pull_exact(session,target)!=data:
            # Revoking the positive marker is enough to prevent new native writes.
            session.call('rm -f '+shlex.quote(P+'/enabled'))
            raise RuntimeError('Итоговая сверка не прошла; разрешение автозапуска снято')
    start_services(session, bool(records), route is not None)
    print('Автозапуск включён.')


def disable(session,out):
    session.call('umask 077; mkdir '+shlex.quote(session.remote))
    session.upload(KIT/'ram_patch.experimental','ram_patch')
    session.upload(HERE/'fs_util','fs_util')
    session.upload(HERE/'supervisor','supervisor')
    session.upload(HERE/'remote_disable.sh','disable.sh')
    r=session.call('/bin/sh '+shlex.quote(session.remote+'/disable.sh')+' '+shlex.quote(session.remote+'/ram_patch'),timeout=55,check=False)
    (out/'disable.log').write_bytes(r.stdout+r.stderr)
    print(r.stdout.decode(errors='replace'),end='')
    if r.returncode or not any(token in r.stdout.splitlines() for token in (b'DISABLED_AND_ORIGINAL_MEMORY_VERIFIED', b'DISABLED_NO_AUDIO_SESSION')):
        raise RuntimeError('Полное отключение не подтверждено; смотри disable.log. Если enabled уже удалён, будущие применения запрещены.')
    print('Патч отключён сейчас и после будущих перезапусков. Файлы пакета оставлены неактивными для диагностики.')

def status(session,out):
    cmd=('for f in '+P+'/owner.txt '+P+'/enabled '+D+'/NbtBtAudioPatch.manifest '+D+'/NbtBtAudioPatch.manifest.disabled; do '
         'if test -f "$f"; then echo "PRESENT $f"; else echo "ABSENT $f"; fi; done; '
         'for f in /fs/ram3/nbt-bt-plugin.log /fs/ram3/nbt-bt-autostart/plugin.log /fs/ram3/nbt-bt-autostart/state /fs/ram3/nbt-bt-autostart/boot.log /fs/ram3/nbt-bt-autostart/selftest.log /fs/ram3/nbt-bt-autostart/patch.log /fs/ram3/nbt-bt-autostart/check.log; do '
         'if test -f "$f"; then echo "$f"; tail -30 "$f"; fi; done')
    cmd += '; echo PROCESS_LIST; pidin arguments'
    cmd += '; if test -x '+P+'/supervisor; then '+P+'/supervisor --status; fi'
    r=session.call(cmd,check=False);(out/'status.log').write_bytes(r.stdout+r.stderr)
    print(r.stdout.decode(errors='replace'))

def main(argv=None, settings=None, connected=None, restart_plan=None):
    from autostart.restart import after_change
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['install','update','disable','status','prepare'])
    p.add_argument('--tested-session',type=Path,help='Папка успешного автомобильного RAM-теста')
    a=p.parse_args(argv);bundle=audit_bundle()
    DATA.mkdir(mode=0o700,exist_ok=True)
    if a.action=='install' and a.tested_session is None:
        from autostart.features import apply
        with operation_session(DATA,settings,connected) as session:
            after = apply(session,'install','audio')
            return after_change(session, 'install', 'audio', after, restart_plan)
    folder=records=None
    if a.action in ('install','prepare'):folder,records=tested_session(a.tested_session)
    out=Path(tempfile.mkdtemp(prefix=datetime.now().strftime('auto-'+a.action+'-%Y%m%d-%H%M%S-'),dir=DATA))
    if a.action=='prepare':
        package(folder,records,out/'package',bundle);print('Пакет подготовлен локально: '+str(out));return
    with operation_session(out, settings, connected) as s:
        try:
            if a.action=='install':install(s,folder,records,out,bundle)
            elif a.action=='update':
                from autostart.update import update
                update(s,out,bundle)
            elif a.action=='disable':disable(s,out)
            else:status(s,out)
            if a.action in ('install', 'update'):
                from patch_state import components
                after = components(s)
                if not after.enabled or not after.autostart or after.blocked:
                    raise RuntimeError('Не удалось подтвердить автозапуск после записи.')
                after_change(s, a.action, 'audio', after, restart_plan)
            elif a.action == 'disable' and restart_plan is not None:
                restart_plan.cancel()
        finally:
            print('Журналы: '+str(out))
if __name__=='__main__':
    try:main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:sys.exit('Остановлено: '+str(e))
