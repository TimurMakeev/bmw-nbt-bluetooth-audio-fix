"""Read-only evidence for the terminal menu. Never infer live RAM from files alone."""
import json
import re

from autostart.manage import P, D, OWNER, latest_observation, sound_confirmed
from host import DATA

R = '/fs/ram3/nbt-bt-autostart'
LOCK = '/fs/ram3/nbt-ram-patch.lock'
MANIFEST = D+'/NbtBtAudioPatch.manifest'
PROBE = f'''
test -d /var/opt/hmi/data/rw && test -d /fs/ram3 || exit 2
for f in {P} {D} {P}/enabled {MANIFEST} {MANIFEST}.disabled {LOCK} {LOCK}/stop /var/opt/hmi/data/rw/.NbtBtAudioPatch-install.lock; do
    if test -e "$f" || test -L "$f"; then echo "FOUND $f"; fi
done
if test -f {P}/owner.txt && test "$(cat {P}/owner.txt)" = "{OWNER.strip()}"; then echo OWNED; fi
if test -f {R}/state; then echo "STATE $(cat {R}/state)"; fi
echo PROCESSES
pidin arguments || exit 3
'''


def active_log(log):
    return (all(word in log for word in (b'APPLY NBTMediaMainApp bytes=1 OK',
            b'APPLY libNmeAvrcp.so bytes=88 OK', b'PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK'))
            and not any(word in log for word in (b'RESTORE', b'FAILED', b'MISMATCH', b'ROLLBACK_', b'ACTIVE_CONTEXT_CHANGED')))


def inspect_patch(session):
    output = session.call(PROBE, timeout=10).stdout.decode(errors='replace')
    markers, sep, processes = output.partition('PROCESSES\n')
    if not sep or not processes.strip():
        raise RuntimeError('Не удалось прочитать процессы NBT. Состояние патча неизвестно.')
    lines = set(markers.splitlines())
    files = {line[6:] for line in lines if line.startswith('FOUND ')}
    owned = 'OWNED' in lines
    enabled = P+'/enabled' in files
    locked = LOCK in files
    busy = LOCK+'/stop' in files or any(f.endswith('-install.lock') for f in files)
    manual = DATA/'active-session.json'
    if busy:
        return 'Идёт установка или откат. Дождитесь завершения и обновите статус.', []
    if not owned and ({P, D, MANIFEST, MANIFEST+'.disabled', P+'/enabled'} & files):
        return 'Обнаружены файлы без подтверждения владельца. Нужна диагностика.', []
    if owned and enabled:
        writer = P+'/ram_patch --apply-enabled'
        active = False
        if locked and writer in processes and 'STATE PATCH_SESSION_RUNNING' in lines:
            log = session.call('tail -40 '+R+'/patch.log', check=False)
            active = log.returncode == 0 and active_log(log.stdout)
        message = 'Обе части RAM-патча активны.' if active else 'Активность RAM-патча не подтверждена.'
        startup = 'Автозапуск включён.' if MANIFEST in files else 'Разрешение есть, manifest отсутствует.'
        return startup+' '+message, [('Отключить автозапуск и откатить патч', 'autostart disable')]
    if manual.is_file():
        recovery = json.loads(manual.read_text(encoding='utf-8'))
        remote = recovery.get('remote', '')
        if recovery.get('identity') == session.identity and re.fullmatch(r'/fs/ram3/nbt-ram-test-[a-zA-Z0-9_-]+', remote):
            running = locked and remote+'/ram_patch --start' in processes
            title = 'Найден процесс ручного RAM-патча.' if running else 'Остался план ручного сеанса. Откат не подтверждён.'
            return title, [('Откатить ручной патч и проверить память', 'rollback')]
    if locked or '/ram_patch --' in processes:
        return 'Есть блокировка или процесс патча. Состояние отката неизвестно.', []
    if owned:
        if MANIFEST in files or MANIFEST+'.disabled' not in files or D not in files:
            return 'Состояние установки неоднозначно. Проверьте подробный статус.', []
        return 'Пакет установлен, автозапуск отключён.', [('Включить патч через обновление V2 с резервной копией', 'autostart update')]
    if manual.is_file():
        return 'Есть незавершённый ручной сеанс другого устройства. Сохраните его план отката.', []
    actions = [('Применить RAM-патч и проверить звук', 'test')]
    observation = latest_observation(DATA)
    if sound_confirmed(observation) and full_plan(observation.parent):
        actions.append(('Установить автозапуск после успешного теста звука', 'autostart install'))
    return 'Пакет и работающий патч не обнаружены.', actions


def full_plan(folder):
    try:
        records = json.loads((folder/'plan.json').read_text(encoding='utf-8'))
        return [r['module'] for r in records] == ['NBTMediaMainApp', 'libNmeAvrcp.so']
    except (OSError, ValueError, KeyError, TypeError):
        return False
