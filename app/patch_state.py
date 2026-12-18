"""Read-only evidence for the terminal menu. Never infer live RAM from files alone."""
from dataclasses import dataclass
import json
import re

from autostart.manage import P, D, OWNER
from host import DATA

R = '/fs/ram3/nbt-bt-autostart'
LOCK = '/fs/ram3/nbt-ram-patch.lock'
MANIFEST = D+'/NbtBtAudioPatch.manifest'
PROBE = f'''
test -d /var/opt/hmi/data/rw && test -d /fs/ram3 || exit 2
for f in {P} {D} {P}/enabled {P}/route_iphone {P}/route.cksum {P}/route.disabled {MANIFEST} {MANIFEST}.disabled {LOCK} {LOCK}/stop /var/opt/hmi/data/rw/.NbtBtAudioPatch-install.lock; do
    if test -e "$f" || test -L "$f"; then echo "FOUND $f"; fi
done
if test -f {P}/owner.txt && test "$(cat {P}/owner.txt)" = "{OWNER.strip()}"; then echo OWNED; fi
if test -f {P}/features; then echo "FEATURES $(cat {P}/features)"; fi
if test -f {R}/state; then echo "STATE $(cat {R}/state)"; fi
if test -f {P}/plan.txt; then
    while read module rest; do
        case "$module" in libNmeAvrcp.so) echo AUDIO_MODULE;; NBTMediaMainApp) echo TIMER_MODULE;; esac
    done < {P}/plan.txt
fi
echo PROCESSES
pidin arguments || exit 3
'''


def active_log(log, audio_only=False):
    expected = [b'APPLY libNmeAvrcp.so bytes=88 OK']
    if not audio_only:
        expected.insert(0, b'APPLY NBTMediaMainApp bytes=1 OK')
    return ([line for line in log.splitlines() if line.startswith(b'APPLY ')] == expected
            and b'PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK' in log.splitlines()
            and not any(word in log for word in (b'RESTORE', b'FAILED', b'MISMATCH', b'ROLLBACK_', b'ACTIVE_CONTEXT_CHANGED')))


@dataclass(frozen=True)
class Components:
    message: str
    enabled: frozenset = frozenset()
    owned: bool = False
    blocked: bool = False
    manual: bool = False
    autostart: bool = False

    @property
    def config(self):
        return self.enabled, self.owned, self.blocked, self.manual, self.autostart


def components(session):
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
        return Components('Идёт установка или откат.', blocked=True)
    if not owned and ({P, D, MANIFEST, MANIFEST+'.disabled', P+'/enabled'} & files):
        return Components('Обнаружен неизвестный пакет. Изменения заблокированы.', blocked=True)
    if owned and enabled:
        flags = [x[9:] for x in lines if x.startswith('FEATURES ')]
        if flags and flags[0] not in ('audio','mic','audio+mic'):
            return Components('Неизвестная конфигурация пакета.', blocked=True)
        audio = flags != ['mic']
        mic_files = {P+'/route_iphone', P+'/route.cksum'}
        mic = mic_files <= files
        if (bool(mic_files & files) != mic or
                (flags and (('mic' in flags[0]) != mic or audio != ('AUDIO_MODULE' in lines)))):
            return Components('Комплект модулей неполный.', blocked=True)
        mic = mic and P+'/route.disabled' not in files
        installed = frozenset(n for n, on in [('audio',audio),('mic',mic)] if on)
        messages = ['Автозапуск включён.' if MANIFEST in files else 'Файл автозапуска отсутствует.']
        if audio:
            audio_only = 'AUDIO_MODULE' in lines and 'TIMER_MODULE' not in lines
            active = False
            if locked and P+'/ram_patch --apply-enabled' in processes and 'STATE PATCH_SESSION_RUNNING' in lines:
                log = session.call('tail -40 '+R+'/patch.log', check=False)
                active = log.returncode == 0 and active_log(log.stdout, audio_only)
            if active:
                messages.append('Аудиопатч активен. Таймер не изменён.' if audio_only else 'Обе части RAM-патча активны.')
            elif lines & {'STATE WAITING_FOR_MEDIA','STATE WAITING_FOR_STABLE_MEDIA'}:
                messages.append('Звук · ожидание Bluetooth.')
            else:
                messages.append('Активность RAM-патча не подтверждена.')
        if mic:
            running = P+'/route_iphone iphone' in processes
            messages.append('Микрофон · служба запущена.' if running else 'Микрофон · запуск не подтверждён.')
        return Components(' '.join(messages), installed, owned=True, autostart=MANIFEST in files)
    if manual.is_file() and not owned:
        recovery = json.loads(manual.read_text(encoding='utf-8'))
        remote = recovery.get('remote', '')
        if recovery.get('identity') == session.identity and re.fullmatch(r'/fs/ram3/nbt-ram-test-[a-zA-Z0-9_-]+', remote):
            if locked or remote+'/ram_patch --start' in processes:
                return Components('Временный аудиопатч. Доступен откат.', frozenset({'audio'}), manual=True)
    if locked or '/ram_patch --' in processes or P+'/route_iphone iphone' in processes:
        return Components('Откат ещё не подтверждён.', blocked=True)
    if owned and (MANIFEST in files or MANIFEST+'.disabled' not in files or D not in files):
        return Components('Состояние установки неоднозначно.', blocked=True)
    return Components('Автозапуск отключён.' if owned else 'Патчи не установлены.', owned=owned)


def inspect_patch(session):
    """Compatibility for on-host status scripts."""
    state = components(session)
    if state.blocked:
        return state.message, []
    if state.manual:
        return state.message, [('Откатить', 'rollback')]
    if state.enabled:
        return state.message, [('Откатить', 'autostart disable')]
    return state.message, [('Поставить', 'autostart update' if state.owned else 'autostart install')]
