#!/usr/bin/env python3
"""Единая терминальная утилита NBT для Windows и macOS."""
import argparse
import json
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import enet
import run
from patch_state import components
from ssh_transport import SessionLost
import ssh_setup
import verify_bundle
from autostart import features, manage, restart
from host import DATA, Settings, adapters


def common(parser):
    parser.add_argument('--host', default=argparse.SUPPRESS, help='Ожидаемый IPv4 ГУ или auto')
    parser.add_argument('--port', type=int, default=argparse.SUPPRESS, help='Порт SSH')
    parser.add_argument('--user', default=argparse.SUPPRESS, help='Пользователь SSH')
    parser.add_argument('--source-ip', default=argparse.SUPPRESS, help='Локальный IP ENET или auto')


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    common(p)
    commands = p.add_subparsers(dest='command')
    descriptions = {
        'menu': 'Интерактивное меню (также открывается без аргументов)',
        'scan': 'Найти автомобили по ENET без открытия SSH',
        'advanced': 'Расширенное меню и настройки',
        'doctor': 'Проверить локальное окружение и ENET, без входа на NBT',
        'pair': 'Проверить и сохранить SSH-ключ своей NBT',
        'check': 'Проверить совместимость без патча медиапроцессов',
        'test': 'Временный аудиопатч с диагностикой',
        'install': 'Установить патч на стоянке и сразу перезапустить NBT',
        'rollback': 'Откатить выбранный патч. Без параметров — прежний временный сеанс',
        'status': 'Прочитать статус, процессы и журналы автозапуска',
        'logs': 'Скачать диагностические журналы',
        'download': 'Скачать два штатных медиамодуля для локального анализа',
        'config': 'Показать настройки или сохранить переданные параметры',
        'autostart': 'Установка и обновление с перезапуском NBT, отключение или подготовка автозапуска',
    }
    for name, description in descriptions.items():
        child = commands.add_parser(name, help=description, description=description)
        common(child)
        if name == 'install':
            child.add_argument('component', choices=('audio','mic'))
        if name == 'rollback':
            child.add_argument('component', choices=('audio','mic'), nargs='?')
        if name in ('check', 'test'):
            child.add_argument('--mode', choices=('both', 'audio', 'timer'), default='both')
        if name == 'test':
            child.add_argument('--skip-baseline', action='store_true', help='Пропустить исходную запись')
            child.add_argument('--capture-iphone', action='store_true', help='Дополнительная HCI-запись через отдельно настроенный pymobiledevice3')
        if name == 'autostart':
            child.add_argument('action', choices=('install', 'update', 'disable', 'prepare'))
            child.add_argument('--tested-session', type=Path, help='Каталог успешного теста на этой машине')
    return p


def settings_for(args):
    values = asdict(Settings.load())
    for name in values:
        if hasattr(args, name):
            values[name] = getattr(args, name)
    if values['source_ip'] == 'auto':
        values['source_ip'] = ''
    return Settings(**values)


def show_settings(settings):
    print(f'NBT: {settings.user}@{settings.host}:{settings.port}')
    print('Локальный IP ENET: '+(settings.source_ip or 'автоматически'))
    print('Локальные данные: '+str(DATA))


def doctor(settings):
    print(f'Python {sys.version.split()[0]} / {sys.platform}')
    show_settings(settings)
    verify_bundle.main()
    from importlib.metadata import PackageNotFoundError, version
    missing = []
    for name in ('paramiko', 'lzokay'):
        try:
            print(name+': '+version(name))
        except PackageNotFoundError:
            missing.append(name)
    if missing:
        raise RuntimeError('Не установлены '+', '.join(missing)+'. Запустите python app/bootstrap.py --setup-only.')
    found = adapters()
    for name, ip in found:
        print(f'ENET-кандидат: {name} — {ip}')
    if not found:
        print('Нет активных проводных интерфейсов с IPv4. Проверьте кабель ENET.')
    elif len(found) > 1 and not settings.source_ip:
        print('Поиск покажет автомобиль вместе с адаптером. Ограничить поиск можно через config --source-ip.')
    print('Вход на NBT не выполнялся. Пароль не запрашивался.')


def collect(settings, modules=False):
    DATA.mkdir(mode=0o700, exist_ok=True)
    prefix = 'download' if modules else 'logs'
    folder = Path(tempfile.mkdtemp(prefix=datetime.now().strftime(prefix+'-%Y%m%d-%H%M%S-'), dir=DATA))
    try:
        with run.Session(folder, settings=settings) as session:
            session.connect()
            if modules:
                for name in run.REMOTE_FILES:
                    payload = session.pull(name)
                    print(f'{name}: {len(payload)} байт, контрольная сумма проверена')
            else:
                manage.status(session, folder)
                session.log('slog.txt', 'sloginfo')
                active = DATA/'active-session.json'
                if active.is_file():
                    recovery = json.loads(active.read_text(encoding='utf-8'))
                    remote = recovery.get('remote', '')
                    import re
                    if (re.fullmatch(r'/fs/ram3/nbt-ram-test-[a-zA-Z0-9_-]+', remote)
                            and recovery.get('identity') == session.identity):
                        session.log('manual-patch.log', 'cat '+remote+'/patch.log')
    finally:
        print('Сохранено локально: '+str(folder))


def dispatch(args, settings, restart_plan=None):
    command = args.command or 'menu'
    if command == 'menu':
        return menu(settings)
    if command == 'advanced':
        return advanced(settings)
    if command == 'scan':
        vehicles = enet.scan(settings)
        for vehicle in vehicles:
            print(vehicle.label())
        if not vehicles:
            print('Автомобили не найдены.')
        return
    if command == 'config':
        if any(hasattr(args, name) for name in asdict(settings)):
            settings.save()
            print('Настройки сохранены. Пароль в них не записывается.')
        return show_settings(settings)
    if command == 'doctor':
        return doctor(settings)
    manage.audit_bundle()
    if command == 'pair':
        return ssh_setup.main(settings)
    if command == 'install' or (command == 'rollback' and args.component):
        return component_command(settings, command, args.component, restart_plan)
    if command == 'autostart' and args.action == 'install' and not args.tested_session:
        return component_command(settings, 'install', 'audio', restart_plan)
    if command in ('check', 'test', 'rollback'):
        options = ['--rollback'] if command == 'rollback' else ['--mode', args.mode]
        if command == 'check':
            options.append('--check-only')
        if command == 'test':
            if args.skip_baseline: options.append('--skip-baseline')
            if args.capture_iphone: options.append('--capture-iphone')
        return run.main(options, settings=settings)
    if command in ('status', 'autostart'):
        options = ['status'] if command == 'status' else [args.action]
        if command == 'autostart' and args.tested_session:
            options += ['--tested-session', str(args.tested_session)]
        return manage.main(options, settings=settings, restart_plan=restart_plan)
    if command in ('logs', 'download'):
        return collect(settings, modules=command == 'download')
    raise ValueError('Неизвестная команда')


MENU = (
    ('Проверить компьютер и ENET', ['doctor']),
    ('Подключиться и сохранить ключ SSH', ['pair']),
    ('Проверить совместимость без патча', ['check']),
    ('Диагностика с временным аудиопатчем', ['test']),
    ('Статус и журналы автозапуска', ['status']),
    ('Откатить временный патч', ['rollback']),
    ('Поставить патч на звук с автозапуском', ['install', 'audio']),
    ('Отключить оба патча и автозапуск', ['autostart', 'disable']),
    ('Скачать журналы диагностики', ['logs']),
    ('Скачать штатные медиамодули', ['download']),
    ('Подготовить пакет автозапуска локально', ['autostart', 'prepare']),
    ('Поставить патч на микрофон с автозапуском', ['install', 'mic']),
    ('Откатить патч на звук', ['rollback', 'audio']),
    ('Откатить патч на микрофон', ['rollback', 'mic']),
    ('Обновить установленный автозапуск с резервной копией', ['autostart', 'update']),
)


def configure(settings):
    values = asdict(settings)
    for field, title in (('host', 'Ожидаемый адрес NBT или auto'), ('port', 'Порт SSH'),
                         ('user', 'Пользователь SSH'), ('source_ip', 'Локальный IP ENET (auto — автоматически)')):
        value = input(f'{title} [{values[field] or "auto"}]: ').strip()
        if value:
            values[field] = int(value) if field == 'port' else ('' if field == 'source_ip' and value == 'auto' else value)
    result = Settings(**values)
    result.save()
    return result


def advanced(settings):
    plan = restart.RestartPlan()
    while True:
        print('\nNBT Bluetooth Audio Fix — Windows / macOS')
        show_settings(settings)
        for index, (title, _) in enumerate(MENU, 1):
            print(f'{index:2}. {title}')
        print(f'{len(MENU)+1}. Настройки подключения')
        print(' 0. Выйти и перезапустить NBT' if plan.pending else ' 0. Выход')
        print('Установка только на стоянке. После установки выход по 0 перезапустит NBT.')
        try:
            choice = input('\nВыберите действие: ').strip()
            if choice == '0':
                plan.finish()
                return
            if choice == str(len(MENU)+1):
                plan.cancel()
                settings = configure(settings)
                continue
            if not choice.isdigit() or not 1 <= int(choice) <= len(MENU):
                print('Введите номер из меню.')
                continue
            args = parser().parse_args(MENU[int(choice)-1][1])
            dispatch(args, settings, plan)
        except restart.RestartError:
            raise
        except EOFError:
            return
        except KeyboardInterrupt:
            plan.cancel()
            print('\nОперация прервана. Уже применённый патч не отменён; используйте откат или отключение автозапуска.')
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            plan.cancel()
            print('\nОшибка: '+str(exc))


ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)


def component_command(settings, action, component, restart_plan=None):
    cars = enet.scan(settings)
    if len(cars) != 1:
        raise RuntimeError('Нужен один автомобиль ENET. Для выбора машины используйте меню.')
    DATA.mkdir(mode=0o700, exist_ok=True)
    with run.Session(DATA, settings=settings) as session:
        session.connect(first_use=True, vehicle=cars[0])
        after = features.apply(session, action, component)
        restart.after_change(session, action, component, after, restart_plan)


def vehicle_menu(session):
    plan = restart.RestartPlan()
    while True:
        try:
            state = components(session)
        except SessionLost:
            session.reconnect()
            state = components(session)
        print('\n'+session.vehicle.label()+' · NBT '+session.identity['host'])
        print(state.message)
        print('Установка только на стоянке. После установки выход по 0 перезапустит NBT.')
        actions = {}
        for index, (key, name) in enumerate(features.LABEL.items(), 1):
            installed = key in state.enabled
            label = ('Откатить' if installed else 'Поставить')+' патч на '+name
            if state.blocked or (state.manual and key != 'audio'):
                label += ' (недоступно)'
            else:
                actions[str(index)] = ('rollback' if installed else 'install', key)
            print(f'  {index}. {label}')
        print('     Патч микрофона переводит и звонки на основной iPhone.')
        prompt = 'Действие (0 — выйти и перезапустить NBT): ' if plan.pending else 'Действие (0 — выход): '
        choice = input(prompt).strip()
        if choice == '0':
            plan.finish(session)
            return choice
        if not session.transport.is_authenticated():
            session.reconnect()
            continue
        if choice not in actions:
            continue
        try:
            action, component = actions[choice]
            after = features.apply(session, action, component, expected=state.config)
            plan.record(session, action, component, after)
        except SessionLost:
            plan.cancel()
            print('Связь прервалась. Обновляю статус без повтора действия.')
            session.reconnect()
        except ERRORS as exc:
            plan.cancel()
            print('Операция не подтверждена. '+str(exc))


def menu(settings):
    manage.audit_bundle()
    while True:
        print('\nBMW NBT Bluetooth Audio Fix · поиск автомобилей по ENET…', flush=True)
        try:
            try:
                vehicles = enet.scan(settings)
            except ERRORS as exc:
                print('Поиск недоступен: '+str(exc))
                vehicles = []
            if vehicles:
                vehicle = enet.choose(vehicles, confirm=True)
                if vehicle:
                    DATA.mkdir(mode=0o700, exist_ok=True)
                    with run.Session(DATA, settings=settings) as session:
                        session.connect(first_use=True, vehicle=vehicle)
                        if vehicle_menu(session) == '0':
                            return
                    continue
            else:
                print('Автомобили не найдены. Проверьте ENET и питание NBT.')
            choice = input('Enter — повторить поиск · 0 — выход: ').strip().lower()
            if choice == '0':
                return
        except restart.RestartError:
            # Do not reconnect after an unconfirmed restart. The Windows launcher
            # keeps the error visible when the process exits with a failure.
            raise
        except ERRORS as exc:
            print('Ошибка: '+str(exc))
            if input('Enter — новый поиск · 0 — выход: ').strip() == '0':
                return
        except (KeyboardInterrupt, EOFError):
            print('\nВыход. Уже применённый патч остаётся активным.')
            return


def main(argv=None):
    args = parser().parse_args(argv)
    dispatch(args, settings_for(args))


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit('Операция прервана. Уже запущенный патч остаётся активным.')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit('Ошибка: '+str(exc))
