"""One NBT restart per confirmed installation session. No background retries."""
import re
import subprocess

import enet
import host


class RestartError(RuntimeError):
    """The package was written, but restarting the head unit was not confirmed."""


class RestartPlan:
    def __init__(self):
        self.target = None
        self.pending = set()

    def cancel(self):
        self.target = None
        self.pending.clear()

    def record(self, session, action, component, state):
        # No-op, temporary session or already installed component.
        if state is None:
            return
        if state.blocked or state.manual or (state.enabled and not state.autostart):
            self.cancel()
            raise RuntimeError('Не удалось подтвердить автозапуск. Перезапуск NBT отменён.')
        target = (session.vehicle, session.identity['host'])
        if target != self.target:
            self.cancel()
        self.pending.intersection_update(state.enabled)
        if action == 'install' and component in state.enabled:
            self.pending.add(component)
        elif action == 'update':
            self.pending.update(state.enabled)
        self.target = target if self.pending else None

    def finish(self, session=None):
        if not self.pending:
            return
        vehicle, ip = self.target
        expected = set(self.pending)
        # Consume the request even if the car accepts it and then drops the link.
        self.cancel()
        sent = False
        try:
            if session is not None:
                from patch_state import components
                if (session.vehicle, session.identity['host']) != (vehicle, ip):
                    raise RuntimeError('Изменилось подключение к автомобилю.')
                state = components(session)
                if state.blocked or not state.autostart or not expected <= state.enabled:
                    raise RuntimeError('Состояние патчей изменилось.')
            if not vehicle or not re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', vehicle.vin):
                raise RuntimeError('Не удалось подтвердить VIN автомобиля.')
            adapter = vehicle.adapter
            if (not enet.valid_peer(ip, adapter) or ip == vehicle.gateway or
                    enet.scan(host.Settings(source_ip=adapter.ip)) != [vehicle]):
                raise RuntimeError('Не удалось однозначно определить прежний автомобиль по ENET.')
            print('Проверяю NBT перед перезапуском…', flush=True)
            with enet.tcp(adapter, vehicle.gateway, enet.DIAG_PORT, 4) as sock:
                diag = enet.Diagnostic(sock)
                diag.require_nbt()
                if diag.head_ip() != ip:
                    raise RuntimeError('Изменился адрес NBT.')
                vin = diag.request(bytes.fromhex('22 f1 90'))[3:].rstrip(b'\x00 ')
                if vin != vehicle.vin.encode('ascii'):
                    raise RuntimeError('VIN головного устройства и автомобиля не совпадают.')
                print('Перезапускаю NBT. Экран и звук ненадолго отключатся.', flush=True)
                sent = True
                # Diagnostic.request targets only the head unit (0x63).
                reply = diag.request(bytes.fromhex('11 01'))
                if reply != bytes.fromhex('51 01'):
                    raise RuntimeError('Неожиданный ответ на перезапуск.')
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            if sent:
                raise RestartError('NBT не подтвердила перезапуск. Повторной команды не будет. '
                                   'Если экран не погас, перезапустите NBT вручную на стоянке.') from exc
            raise RestartError(f'Команда перезапуска не отправлена. {exc} '
                               'Перезапустите NBT вручную на стоянке.') from exc
        print('NBT приняла команду. Дождитесь загрузки iDrive. Заново ставить патчи не нужно.', flush=True)


def after_change(session, action, component, state, plan=None):
    """Interactive callers own their plan. A standalone command finishes here."""
    if state is None:
        return
    pending = plan if plan is not None else RestartPlan()
    pending.record(session, action, component, state)
    if plan is None:
        pending.finish()
