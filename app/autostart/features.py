"""One selected car, one component change, and no interactive media preflight."""
import contextlib
import tempfile
from datetime import datetime
from pathlib import Path

import patch_state
import run
from autostart import manage as m
from autostart import update

PHONE_FILES = (
    '/opt/conn/bin/Connectivity',
    '/opt/conn/lib/libphoneservice.so',
    '/opt/sys/lib/libsys_dsi_colibry.so.3',
)
# Match complete stacks. Mixing individually known versions is not sufficient.
PHONE_STACKS = {
    ('7496023195c4dce21d773be775b90109eb3500963056870363ce4a9a96869646',
     '3fd689183b3f0958e15e635f329ff0f7d663f3cf06c96a5e5497d3450975a623',
     'dc4722d57c5addf721b363dcd5f39cd7d7b81128d722a14c7f527e2f53065b5a'),
    ('3662af1f7d67ef45bd1f49fb48ecce5d9218219aaedc6f507ad5613a57343397',
     '2ef9aa8cc4315dc39aad4741c0d2501cb43352969313ef0ac6761cd89517a44d',
     '4b681012c80cb4a6abc1978231f9e30ec8182e4ed458ba697e09752db66bb3c3'),
}
LABEL = {'audio': 'звук', 'mic': 'микрофон'}


def microphone(session):
    phone = {path: m.pull_exact(session, path) for path in PHONE_FILES}
    if tuple(m.sha(data) for data in phone.values()) not in PHONE_STACKS:
        raise RuntimeError('Версия телефонных модулей NBT не поддерживается. Настройки не изменены.')
    return (m.HERE/'route_iphone').read_bytes(), m.checksums(phone)


def apply(session, action, component, expected=None):
    if component not in LABEL or action not in ('install', 'rollback'):
        raise ValueError('Неизвестная операция')
    bundle = m.audit_bundle()
    state = patch_state.components(session)
    if expected is not None and state.config != expected:
        raise RuntimeError('Состояние изменилось. Выберите действие заново.')
    if state.blocked:
        raise RuntimeError(state.message)
    if state.manual:
        if (action, component) != ('rollback', 'audio'):
            raise RuntimeError('Сначала завершите временный сеанс.')
        return run.main(['--rollback'], settings=session.settings, connected=session)
    if (component in state.enabled) == (action == 'install'):
        print('Уже установлено.' if action == 'install' else 'Уже отключено.')
        return
    target = state.enabled ^ {component}
    operation = 'disable' if not target else 'update' if state.owned else 'install'
    run.DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    prefix = datetime.now().strftime('auto-'+operation+'-%Y%m%d-%H%M%S-')
    out = Path(tempfile.mkdtemp(prefix=prefix, dir=run.DATA))
    print(('Установка' if action == 'install' else 'Откат')+' · '+LABEL[component]+'…', flush=True)
    try:
        with run.operation_session(out, session.settings, connected=session) as car, \
                (out/'installer.log').open('w', encoding='utf-8') as log, contextlib.redirect_stdout(log):
            if operation == 'disable':
                m.disable(car, out)
            else:
                route = microphone(car) if 'mic' in target else None
                if operation == 'update':
                    update.update(car, out, bundle, route=route, selected=target)
                else:
                    records = []
                    if 'audio' in target:
                        for name in m.REMOTE_FILES:
                            car.pull(name)
                        records = m.firmware_plan(out)
                    m.install(car, out, records, out, bundle, route=route, direct=True)
        after = patch_state.components(session)
        if after.blocked or after.enabled != target or (target and not after.autostart):
            raise RuntimeError('Не удалось подтвердить итоговые настройки автозапуска.')
    except Exception:
        print('Журнал · '+str(out))
        raise
    print('Патч установлен. Автозапуск включён.' if action == 'install' else 'Патч отключён. Автозапуск для него снят.')
    return after
