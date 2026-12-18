"""Simulate local menus and ENET. Never connect to a real car."""
import contextlib
import io
import socket
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import MagicMock, patch

import enet
import host
import nbt
import patch_state
from autostart import manage, restart, update
from test_enet import CAR, HEAD, Gateway

Diagnostic = enet.Diagnostic


def active(*keys):
    return patch_state.Components('ok', frozenset(keys), bool(keys), autostart=bool(keys))


class RestartTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.use = stack.enter_context
        self.out = self.use(contextlib.redirect_stdout(io.StringIO()))
        self.session = MagicMock(vehicle=CAR, identity={'host': HEAD})
        self.scan = self.use(patch('enet.scan', return_value=[CAR]))
        self.tcp = self.use(patch('enet.tcp'))
        self.diag = self.use(patch('enet.Diagnostic')).return_value
        self.diag.head_ip.return_value = HEAD
        self.diag.request.side_effect = self.answer
        self.current = active()
        self.use(patch('nbt.components', side_effect=lambda s: self.current))
        self.use(patch('patch_state.components', side_effect=lambda s: self.current))
        self.apply = self.use(patch('nbt.features.apply', side_effect=self.change))
        self.use(patch('nbt.run.Session')).return_value.__enter__.return_value = self.session
        folder = Path(self.use(tempfile.TemporaryDirectory()))
        self.use(patch('nbt.DATA', folder))
        self.use(patch.object(manage, 'DATA', folder))

    def answer(self, data):
        if data == bytes.fromhex('22 f1 90'):
            return bytes.fromhex('62 f1 90') + CAR.vin.encode()
        self.assertEqual(data, bytes.fromhex('11 01'))
        return bytes.fromhex('51 01')

    def change(self, session, action, key, expected=None):
        self.assertEqual(self.count(), 0)
        self.current = active(*(self.current.enabled ^ {key}))
        return self.current

    def count(self):
        return sum(c.args == (bytes.fromhex('11 01'),) for c in self.diag.request.call_args_list)

    def menu(self, *answers):
        with patch('builtins.input', side_effect=answers) as ask:
            self.assertEqual(nbt.vehicle_menu(self.session), '0')
        return ask

    def test_two_installs_one_restart_on_exit(self):
        ask = self.menu('1', '2', '0')
        self.assertIn('перезапустить NBT', ask.call_args.args[0])
        self.assertEqual(self.count(), 1)
        self.diag.require_nbt.assert_called_once()
        self.tcp.assert_called_once_with(CAR.adapter, CAR.gateway, enet.DIAG_PORT, 4)
        self.session.reconnect.assert_not_called()

    def test_one_patch_then_exit(self):
        self.menu('2', '0')
        self.assertEqual(self.count(), 1)

    def test_keep_one_new_patch(self):
        self.menu('2', '1', '2', '0')
        self.assertEqual(self.count(), 1)

    def test_undo_only_new_patch(self):
        self.current = active('audio')
        self.menu('2', '2', '0')
        self.scan.assert_not_called()

    def test_no_change_or_rollback(self):
        self.menu('0')
        self.current = active('mic', 'audio')
        self.menu('2', '0')
        self.scan.assert_not_called()

    def test_interrupted_or_failed_install(self):
        with self.assertRaises(KeyboardInterrupt):
            self.menu('1', KeyboardInterrupt())
        self.apply.side_effect = RuntimeError('failed')
        self.menu('2', '0')
        self.tcp.assert_not_called()

    def test_cli_install_restarts_immediately(self):
        nbt.main(['install', 'mic'])
        self.assertEqual(self.count(), 1)

    def test_cli_noop(self):
        self.apply.return_value = None
        self.apply.side_effect = None
        nbt.main(['install', 'audio'])
        self.tcp.assert_not_called()

    def test_advanced_menu_defers_both(self):
        choices = [str(n) for n, (_, args) in enumerate(nbt.MENU, 1) if args[0]=='install']
        with patch('builtins.input', side_effect=[*choices, '0']):
            nbt.advanced(host.Settings())
        self.assertEqual(self.apply.call_count, 2)
        self.assertEqual(self.count(), 1)

    def test_explicit_update_restarts_even_with_both_present(self):
        self.current = active('audio', 'mic')
        with patch.object(update, 'update'), patch('autostart.manage.operation_session') as op:
            op.return_value.__enter__.return_value = self.session
            manage.main(['update'])
        self.assertEqual(self.count(), 1)

    def test_unconfirmed_update(self):
        with patch.object(update, 'update'), patch('autostart.manage.operation_session') as op:
            op.return_value.__enter__.return_value = self.session
            with self.assertRaises(RuntimeError):
                manage.main(['update'])
        self.tcp.assert_not_called()

    def test_vin_absent_or_different(self):
        self.session.vehicle = replace(CAR, vin='')
        with self.assertRaisesRegex(restart.RestartError, 'VIN'):
            self.menu('1','0')
        self.tcp.assert_not_called()
        self.session.vehicle = CAR
        self.diag.request.side_effect = [b'\x62\xf1\x90WBA00000000000002']
        with self.assertRaisesRegex(restart.RestartError, 'VIN'):
            self.menu('2','0')
        self.assertEqual(self.count(), 0)

    def test_head_or_gateway_changed(self):
        self.scan.return_value = [replace(CAR, gateway='192.0.2.3')]
        with self.assertRaises(restart.RestartError):
            self.menu('1','0')
        self.tcp.assert_not_called()
        self.scan.return_value = [CAR]
        self.diag.head_ip.return_value = '192.0.2.33'
        with self.assertRaises(restart.RestartError):
            self.menu('2','0')
        self.diag.request.assert_not_called()

    def test_timeout_after_send_consumes_request(self):
        plan = restart.RestartPlan()
        plan.record(self.session, 'install', 'audio', active('audio'))
        self.diag.request.side_effect = [self.answer(bytes.fromhex('22 f1 90')), TimeoutError()]
        with self.assertRaisesRegex(restart.RestartError, 'не подтвердила'):
            plan.finish()
        plan.finish()
        self.assertEqual(self.count(), 1)

    def test_changed_configuration_at_exit(self):
        plan = restart.RestartPlan()
        plan.record(self.session, 'install', 'audio', active('audio'))
        with self.assertRaisesRegex(restart.RestartError, 'изменилось'):
            plan.finish(self.session)
        self.tcp.assert_not_called()

    def test_enet_exchange_on_loopback(self):
        class HeadUnit(Gateway):
            def reply(self, request):
                if request == bytes.fromhex('22 f1 90'):
                    return bytes.fromhex('62 f1 90') + CAR.vin.encode()
                if request == bytes.fromhex('11 01'):
                    return bytes.fromhex('51 01')
                return super().reply(request)

        peer = HeadUnit('nbt')
        self.addCleanup(peer.close)
        self.tcp.side_effect = lambda *args: socket.create_connection(('127.0.0.1', peer.port), 2)
        with patch('enet.Diagnostic', Diagnostic):
            self.menu('1', '2', '0')
        self.assertEqual([x.hex() for x in peer.requests], ['22f101', '22172a', '22f190', '1101'])
        self.assertIn('NBT приняла команду', self.out.getvalue())

    def test_multiple_gateways_block_reset(self):
        self.scan.return_value = [CAR, replace(CAR, gateway='192.0.2.3')]
        with self.assertRaises(restart.RestartError):
            self.menu('1', '0')
        self.tcp.assert_not_called()

    def test_unknown_head_unit(self):
        self.diag.require_nbt.side_effect = RuntimeError('unsupported')
        with self.assertRaises(restart.RestartError):
            self.menu('1', '0')
        self.diag.request.assert_not_called()

    def test_no_rescan_or_reconnect_after_lost_reply(self):
        self.diag.request.side_effect = [self.answer(bytes.fromhex('22 f1 90')), TimeoutError()]
        with patch('builtins.input', side_effect=['', '1', '0']):
            with self.assertRaises(restart.RestartError):
                nbt.menu(host.Settings())
        self.session.reconnect.assert_not_called()
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.scan.call_count, 2)
