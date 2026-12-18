"""Upgrade only an identified, intact installed package; preserve evidence first."""
import json
import re
import shlex
from pathlib import Path
from autostart import manage as m

RUNTIME_FILES = frozenset('features route_iphone route.cksum owner.txt ram_patch fs_util supervisor autostart.version boot.sh plan.txt plan.json vehicle.cksum plugin.manifest.original installation.json'.split())


def manifest_entries(data):
    result = {}
    for line in data.decode('ascii').splitlines():
        fields = line.split()
        if len(fields) != 3 or not all(re.fullmatch(r'[0-9]+', x) for x in fields[:2]):
            raise ValueError('Некорректная контрольная ведомость установленного пакета')
        checksum, size, path = fields
        allowed = {m.P+'/'+n for n in RUNTIME_FILES} | {m.D+'/'+n for n in m.PLUGIN_FILES}
        if path not in allowed or path in result:
            raise ValueError('Неожиданный или повторный путь установленного пакета: '+path)
        result[path] = [checksum.encode(), size.encode()]
    required = {m.P+'/'+n for n in ('owner.txt','ram_patch','boot.sh','plan.txt','plan.json','vehicle.cksum','plugin.manifest.original','installation.json')} | {m.D+'/'+n for n in m.PLUGIN_FILES}
    if not required <= result.keys():
        raise ValueError('Контрольная ведомость установленного пакета неполна')
    return result


def backup(session, out):
    if m.pull_exact(session,m.P+'/owner.txt') != m.OWNER.encode():
        raise RuntimeError('Не найден собственный установленный пакет; обновление запрещено')
    manifest = m.pull_exact(session,m.P+'/package.cksum')
    entries = manifest_entries(manifest)
    files = {}
    for path, checksum in entries.items():
        actual_path = path
        if path == m.D+'/NbtBtAudioPatch.manifest':
            present = session.call('test -f '+shlex.quote(path),check=False)
            if present.returncode == 1: actual_path += '.disabled'
            elif present.returncode: raise RuntimeError('Не удалось проверить manifest')
        data = m.pull_exact(session,actual_path)
        if m.crc(data) != checksum: raise RuntimeError('Установленный файл изменён: '+path)
        files[path] = data
        relative = 'runtime/'+path[len(m.P)+1:] if path.startswith(m.P+'/') else 'plugin/'+path[len(m.D)+1:]
        dest = out/'previous'/relative
        dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
    (out/'previous/package.cksum').write_bytes(manifest)
    (out/'connection.json').write_text(json.dumps(session.identity,indent=2)+'\n',encoding='utf-8')
    return manifest,files


def update(session,out,bundle,*,route=None,selected=None):
    print('Сохраняю установленный комплект и состояние NBT до изменений.',flush=True)
    old_manifest,old = backup(session,out)
    for name,cmd in (
        ('before-threads.log','pidin threads'),
        ('before-hmi-backtrace.log','pidin -p HmiMain3D backtrace'),
        ('before-helper-fds.log','pidin -p ram_patch fds'),
        ('before-slog.log','sloginfo'),
    ):
        result=session.call(cmd,timeout=15,check=False)
        (out/name).write_bytes(result.stdout+result.stderr)
    m.status(session,out)
    (out/'status.log').rename(out/'before-status.log')
    originals=out/'originals';originals.mkdir()
    old_mode=old.get(m.P+'/features', b'audio').strip()
    if old_mode not in (b'audio', b'mic', b'audio+mic'):
        raise RuntimeError('Неизвестный состав установленного пакета')
    existing=[old.get(m.P+'/'+n) for n in ('route_iphone','route.cksum')]
    if any(v is not None for v in existing) and not all(existing):
        raise RuntimeError('Неполный комплект микрофона')
    if selected is None:
        if route is None and all(existing):
            disabled = session.call('test -f '+m.P+'/route.disabled',check=False).returncode
            if disabled not in (0, 1):
                raise RuntimeError('Не удалось определить состояние микрофона. Обновление остановлено.')
            if disabled == 1:
                from autostart.features import microphone
                route=microphone(session)
        selected=({'audio'} if old_mode!=b'mic' else set()) | ({'mic'} if route else set())
    if not selected or not selected <= {'audio','mic'} or ('mic' in selected) != (route is not None):
        raise RuntimeError('Несогласованный состав пакета')
    records=[]
    if 'audio' in selected:
        for name in m.REMOTE_FILES:
            data=session.pull(name)
            (originals/name).write_bytes(data)
        (originals/'download-origins.txt').write_bytes((out/'download-origins.txt').read_bytes())
        records=m.firmware_plan(originals)
        m.write_plan(records,originals)
        if old_mode!=b'mic':
            if old[m.P+'/plan.txt'] != (originals/'plan.txt').read_bytes():
                raise RuntimeError('План аудиопатча изменился. Автоматическая миграция запрещена.')
            paths=m.origins(originals)
            expected=m.checksums({paths[n]:(originals/n).read_bytes() for n in m.REMOTE_FILES})
            if {tuple(x.split()) for x in old[m.P+'/vehicle.cksum'].splitlines()} != {tuple(x.split()) for x in expected.splitlines()}:
                raise RuntimeError('Штатные файлы или их пути изменились после исходной установки')
    files,_=m.package(originals,records,out/'package',bundle,route=route)
    session.call('umask 077; mkdir '+shlex.quote(session.remote)+' && mkdir '+shlex.quote(session.remote+'/runtime')+' '+shlex.quote(session.remote+'/plugin'))
    for name,data in files.items():m.upload_bytes(session,out,name,data)
    m.upload_bytes(session,out,'previous.cksum',old_manifest)
    session.upload(m.HERE/'loader_check','loader_check')
    probes=(
        ('new-plugin-check.log','LD_LIBRARY_PATH=/opt/hmi/lib:/opt/sys/lib:/lib:/usr/lib '+shlex.quote(session.remote+'/loader_check')+' '+shlex.quote(session.remote+'/plugin/libNbtBtAudioPatch.so'),'PLUGIN_NOLOAD_PIN_OK_FACTORY_NOT_TESTED'),
        ('new-lock-selftest.log',shlex.quote(session.remote+'/runtime/supervisor')+' --selftest','SUPERVISOR_LOCK_EXEC_SELFTEST_OK'),
        ('new-helper-selftest.log',shlex.quote(session.remote+'/runtime/ram_patch')+' --selftest','SELFTEST_OK'),
    )
    for name,cmd,success in probes:
        if name=='new-helper-selftest.log' and not records:
            continue
        result=session.call(cmd,timeout=25,check=False);(out/name).write_bytes(result.stdout+result.stderr)
        if result.returncode or success.encode() not in result.stdout:
            raise RuntimeError('Самопроверка не пройдена: '+name+'. Старый комплект ещё не отключался.')
    print('Самопроверки пройдены. Отключаю старый запуск, проверяю откат и устанавливаю обновление.',flush=True)
    session.upload(m.HERE/'remote_update.sh','update.sh')
    result=session.call('/bin/sh '+shlex.quote(session.remote+'/update.sh')+' '+shlex.quote(session.remote),timeout=100,check=False)
    (out/'update.log').write_bytes(result.stdout+result.stderr)
    if result.returncode or b'UPDATED_V2_VERIFIED backup=' not in result.stdout:
        raise RuntimeError('Обновление не подтверждено; подробности в update.log. При отключении старого пакета он не включается обратно автоматически.')
    for name,data in files.items():
        target = m.P+'/'+name[8:] if name.startswith('runtime/') else m.D+'/'+name[7:] if name.startswith('plugin/') else None
        if target and m.pull_exact(session,target)!=data:
            session.call('rm -f '+shlex.quote(m.P+'/enabled'))
            raise RuntimeError('Сверка обновления не прошла; автозапуск отключён')
    remote_backup=m.P.rsplit('/',1)[0]+'/.NbtBtAudioPatch-backup-'+Path(session.remote).name
    (out/'update-receipt.json').write_text(json.dumps(dict(schema=2,backup=remote_backup,identity=session.identity,bundle=bundle,new_hmi_factory_tested=False),indent=2)+'\n',encoding='utf-8')
    m.start_services(session, bool(records), route is not None)
    m.status(session,out)
    print('Обновление установлено. Резервная копия на NBT · '+remote_backup)
    if old[m.D+'/NbtBtAudioPatch.xml'] != files['plugin/NbtBtAudioPatch.xml']:
        print('Меню iDrive обновится при следующей полной загрузке NBT.')
