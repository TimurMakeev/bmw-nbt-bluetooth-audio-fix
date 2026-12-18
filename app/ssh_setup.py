#!/usr/bin/env python3
"""Enroll this vehicle's SSH host key; never apply a patch."""
from host import DATA
from run import Session


def main(settings=None):
    DATA.mkdir(mode=0o700, exist_ok=True)
    print('Подключите свою NBT по ENET. При закрытом порте программа запросит открытие SSH.')
    with Session(DATA, settings=settings) as session:
        session.connect(first_use=True)
        print('Подключение к QNX проверено. Ключ сохранён: '+str(session.known))


if __name__ == '__main__':
    main()
