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

import run
import ssh_setup
import verify_bundle
from autostart import manage
from host import DATA, Settings, adapters


def common(parser):
    parser.add_argument('--host', default=argparse.SUPPRESS, help='IPv4 головного устройства')
    parser.add_argument('--port', type=int, default=argparse.SUPPRESS, help='Порт SSH')
    parser.add_argument('--user', default=argparse.SUPPRESS, help='Пользователь SSH')
    parser.add_argument('--source-ip', default=argparse.SUPPRESS, help='Локальный IP ENET или auto')


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    common(p)
    commands = p.add_subparsers(dest='command')
    descriptions = {
        'menu': 'Интерактивное меню (также открывается без аргументов)',
        'doctor': 'Проверить локальное окружение и ENET, без входа на NBT',
        'pair': 'Проверить и сохранить SSH-ключ своей NBT',
        'check': 'Проверить совместимость без патча медиапроцессов',
        'test': 'Применить RAM-патч и проверить голосовое',
        'rollback': 'Отменить временный патч и проверить память',
        'status': 'Прочитать статус, процессы и журналы автозапуска',
        'logs': 'Скачать диагностические журналы',
        'download': 'Скачать два штатных медиамодуля для локального анализа',
        'config': 'Показать настройки или сохранить переданные параметры',
        'autostart': 'Установка, обновление, отключение или подготовка автозапуска',
    }
    for name, description in descriptions.items():
        child = commands.add_parser(name, help=description, description=description)
        common(child)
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
        raise RuntimeError('Не установлены '+', '.join(missing)+'. Запустите python bootstrap.py --setup-only.')
    found = adapters()
    for name, ip in found:
        print(f'ENET-кандидат: {name} — {ip}')
    if not found:
        print('Активные ENET-адреса 169.254.x.x не найдены; для статического адреса используйте config --source-ip.')
    elif len(found) > 1 and not settings.source_ip:
        print('Выберите один локальный IP командой config --source-ip; подключение при неоднозначности запрещено.')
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


def dispatch(args, settings):
    command = args.command or 'menu'
    if command == 'menu':
        return menu(settings)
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
        return manage.main(options, settings=settings)
    if command in ('logs', 'download'):
        return collect(settings, modules=command == 'download')
    raise ValueError('Неизвестная команда')


MENU = (
    ('Проверить компьютер и ENET', ['doctor']),
    ('Подключиться и сохранить ключ SSH', ['pair']),
    ('Проверить совместимость без патча', ['check']),
    ('Запустить тест голосового с RAM-патчем', ['test']),
    ('Статус и журналы автозапуска', ['status']),
    ('Откатить временный патч', ['rollback']),
    ('Установить автозапуск после успешного теста', ['autostart', 'install']),
    ('Отключить автозапуск и откатить патч', ['autostart', 'disable']),
    ('Скачать журналы диагностики', ['logs']),
    ('Скачать штатные медиамодули', ['download']),
    ('Подготовить пакет автозапуска локально', ['autostart', 'prepare']),
    ('Обновить установленный автозапуск с резервной копией', ['autostart', 'update']),
)


def configure(settings):
    values = asdict(settings)
    for field, title in (('host', 'Адрес NBT'), ('port', 'Порт SSH'),
                         ('user', 'Пользователь SSH'), ('source_ip', 'Локальный IP ENET (auto — автоматически)')):
        value = input(f'{title} [{values[field] or "auto"}]: ').strip()
        if value:
            values[field] = int(value) if field == 'port' else ('' if field == 'source_ip' and value == 'auto' else value)
    result = Settings(**values)
    result.save()
    return result


def menu(settings):
    while True:
        print('\nNBT Bluetooth Audio Fix — Windows / macOS')
        show_settings(settings)
        for index, (title, _) in enumerate(MENU, 1):
            print(f'{index:2}. {title}')
        print('13. Настройки подключения\n 0. Выход (уже запущенный патч продолжит работать)')
        try:
            choice = input('\nВыберите действие: ').strip()
            if choice == '0':
                return
            if choice == '13':
                settings = configure(settings)
                continue
            if not choice.isdigit() or not 1 <= int(choice) <= len(MENU):
                print('Введите номер из меню.')
                continue
            args = parser().parse_args(MENU[int(choice)-1][1])
            dispatch(args, settings)
        except EOFError:
            return
        except KeyboardInterrupt:
            print('\nОперация прервана. Уже применённый патч не отменён; используйте откат или отключение автозапуска.')
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            print('\nОшибка: '+str(exc))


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
