#!/usr/bin/env python3
"""Create a local environment once, then launch the cross-platform terminal app."""
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIP_INDEX = 'https://mirrors.aliyun.com/pypi/simple/'


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if sys.version_info < (3, 10):
        raise SystemExit('Нужен Python 3.10 или новее. Запустите bootstrap.py этим интерпретатором.')
    if '-h' in args or '--help' in args:
        return subprocess.call([sys.executable, str(HERE/'nbt.py'), *args])
    environment = HERE.parent/'.venv'
    python = environment/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not python.is_file():
        print('Подготавливаю локальное окружение Python…', flush=True)
        venv.EnvBuilder(with_pip=True).create(environment)
    requirements = HERE/'requirements.txt'
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
    receipt = environment/'.nbt-requirements.sha256'
    if not receipt.is_file() or receipt.read_text(encoding='utf-8').strip() != digest:
        print('Устанавливаю зависимости терминальной утилиты…', flush=True)
        subprocess.run([
            str(python), '-m', 'pip', 'install', '--index-url', PIP_INDEX,
            '--disable-pip-version-check', '-r', str(requirements),
        ], check=True)
        receipt.write_text(digest+'\n', encoding='utf-8', newline='\n')
    subprocess.run([str(python), str(HERE/'verify_bundle.py')], check=True)
    if args == ['--setup-only']:
        print('Готово. Запуск меню: python app/bootstrap.py')
        return 0
    return subprocess.call([str(python), str(HERE/'nbt.py'), *args])


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit('Операция прервана. Проверьте состояние перед повторным запуском.')
    except (OSError, subprocess.SubprocessError) as exc:
        sys.exit('Не удалось запустить утилиту: '+str(exc))
