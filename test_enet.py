"""Portable ENET tests. All real traffic is redirected to ephemeral loopback sockets."""
import contextlib
import hashlib
import io
import json
import os
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import paramiko

import enet
import host
import nbt
import patch_state as state
import private_access as vault
import run
import ssh_transport
from test_ssh_transport import LoopbackServer

NIC = host.Adapter('Ethernet', '192.0.2.4', 24, 7)
CAR = enet.Vehicle(NIC, '192.0.2.1', 'WBA00000000000001')
HEAD = '192.0.2.22'
SEED = b'01234567'
FAKE_ACCESS = (65537, 2**1024-109)


def frame(kind, data):
    return struct.pack('!IH', len(data), kind)+data


def exact(sock, size):
    buf = b''
    while len(buf) < size:
        block = sock.recv(size-len(buf))
        if not block:
            raise EOFError
        buf += block
    return buf


class Gateway:
    """Independent HSFZ peer with routing ACK, keepalive and UDS response-pending."""
    def __init__(self, mode):
        self.mode = mode
        self.requests = []
        self.done = threading.Event()
        self.opened = threading.Event()
        self.error = None
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen()
        self.listener.settimeout(2)
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        try:
            sock, _ = self.listener.accept()
            with sock:
                sock.settimeout(2)
                while True:
                    n, kind = struct.unpack('!IH', exact(sock, 6))
                    data = exact(sock, n)
                    if kind == 0x13:
                        assert data == b'\0\xf4'
                        continue
                    assert kind == 1 and data[:2] == b'\xf4\x63'
                    req = data[2:]
                    self.requests.append(req)
                    if self.mode == 'drop':
                        return
                    if self.mode == 'stall':
                        self.done.wait(2)
                        return
                    reply = self.reply(req)
                    pending = bytes([0x63, 0xf4, 0x7f, req[0], 0x78])
                    sock.sendall(frame(2, data)+frame(0x12, b'')+frame(1, pending))
                    sock.sendall(frame(1, b'\x62\xf4'+reply)+frame(1, b'\x63\xf4'+reply))
        except (EOFError, ConnectionResetError, BrokenPipeError):
            pass
        except BaseException as exc:
            self.error = exc

    def reply(self, req):
        if req == bytes.fromhex('22 f1 01'):
            btld = {'evo': 0x1ffd, 'unknown': 0x7777}.get(self.mode, 0x1275)
            return bytes.fromhex('62 f1 01 99 01 00 00 22 33 01 02 03 06')+struct.pack('!I', btld)+b'xyz'
        if req == bytes.fromhex('22 17 2a'):
            return bytes.fromhex('62 17 2a 00')+socket.inet_aton(HEAD)
        if req == b'\x10\x03':
            return b'\x50\x03'
        if req == bytes.fromhex('31 01 fd 2e ff ff ff ff'):
            return bytes.fromhex('71 01 fd 2e')+SEED
        if req.startswith(bytes.fromhex('31 01 fd 2f')):
            digest = hashlib.md5(bytes.fromhex('ffffffff00001275')+SEED, usedforsecurity=False).digest()
            value = pow(int.from_bytes(digest[::-1], 'big'), *FAKE_ACCESS)
            expected = struct.pack('>32I', *[(value >> (32*i)) & 0xffffffff for i in range(32)])
            assert req == bytes.fromhex('31 01 fd 2f 00 00 00 20')+expected
            return bytes.fromhex('71 01 fd 2f')
        assert req == bytes.fromhex('31 01 fd ac')
        if self.mode == 'denied':
            return bytes.fromhex('7f 31 33')
        self.opened.set()
        return bytes.fromhex('71 01 fd ac')

    def close(self):
        self.done.set()
        self.thread.join(3)
        self.listener.close()
        if self.error:
            raise self.error


class DiagnosticErrorTests(unittest.TestCase):
    def test_incorrect_tester_address(self):
        for body in (b'\x12\x34', b'', b'\x12', b'\x12\x34\x56'):
            with self.subTest(body=body):
                sock = MagicMock()
                sock.recv.side_effect = [enet.HEADER.pack(len(body), 0x40), body]
                with self.assertRaisesRegex(RuntimeError, 'адрес диагностического тестера') as exc:
                    enet.Diagnostic(sock).request(b'\x22\xf1\x01')
                self.assertIn('0x0040', str(exc.exception))
                self.assertEqual('0x12, полученный: 0x34' in str(exc.exception), len(body) == 2)
                sock.sendall.assert_called_once()


class PortableBundleTests(unittest.TestCase):
    def test_shipped_records_work_from_an_empty_profile_without_network(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {'HOME': home, 'USERPROFILE': home}), \
                patch('socket.socket', side_effect=AssertionError('Unexpected network access')), \
                patch('getpass.getpass', side_effect=AssertionError('Unexpected prompt')):
            self.assertTrue(all(enet.read_access()))
            self.assertTrue(ssh_transport.ssh_password(host.Settings(), CAR))
            self.assertEqual(list(Path(home).iterdir()), [])

    def test_manifest_covers_both_portable_records(self):
        manifest = json.loads((vault.RESOURCES.parent/'autostart/manifest.json').read_text(encoding='utf-8'))
        for name in (vault.ENET, vault.SSH):
            path = vault.RESOURCES/(name+'.bin')
            self.assertEqual(manifest['files']['resources/'+path.name], hashlib.sha256(path.read_bytes()).hexdigest())


class NetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = paramiko.RSAKey.generate(2048)
        cls.other = paramiko.RSAKey.generate(2048)

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.stack = stack
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(ssh_transport, 'DATA', self.folder))
        self.known = self.folder/'known_hosts'
        self.password = os.urandom(16).hex()
        self.prompt = stack.enter_context(patch('ssh_transport.getpass.getpass', return_value=self.password))
        stack.enter_context(patch.object(vault, 'RESOURCES', self.folder))
        self.credential = self.folder/'nbt-ssh-password.bin'
        self.credential.write_bytes(vault.seal(vault.SSH, self.password.encode()))
        self.access = self.folder/'nbt-access.bin'
        params = json.dumps([format(v, 'x') for v in FAKE_ACCESS]).encode()
        self.access.write_bytes(vault.seal(vault.ENET, params))
        stack.enter_context(patch.object(enet, 'scan', return_value=[CAR]))
        stack.enter_context(patch.object(enet, 'tcp', side_effect=self.route))
        self.session = stack.enter_context(run.Session(self.folder, host.Settings(), self.known))
        self.server = None
        self.attempts = 0
        self.output = io.StringIO()
        stack.enter_context(contextlib.redirect_stdout(self.output))
        stack.enter_context(contextlib.redirect_stderr(self.output))
        self.pin(self.key)

    def tearDown(self):
        self.session.close()
        for secret in (self.password, format(FAKE_ACCESS[1], 'x'), self.key.get_base64()):
            self.assertNotIn(secret, self.output.getvalue())
            for file in self.folder.iterdir():
                if file != self.known:
                    self.assertNotIn(secret.encode(), file.read_bytes())

    def pin(self, key):
        keys = paramiko.HostKeys()
        keys.add(HEAD, key.get_name(), key)
        keys.save(str(self.known))

    def peer(self, mode):
        self.gateway = Gateway(mode)
        self.stack.callback(self.gateway.close)
        self.server = None

    def route(self, adapter, ip, port, timeout):
        self.assertEqual(adapter, NIC)
        if port == 6801:
            self.assertEqual(ip, CAR.gateway)
            return socket.create_connection(('127.0.0.1', self.gateway.port), timeout)
        self.assertEqual((ip, port), (HEAD, 22))
        self.attempts += 1
        mode = self.gateway.mode
        if mode == 'unreachable':
            raise OSError('no route')
        if mode == 'timeout':
            raise TimeoutError
        if mode != 'open' and (not self.gateway.opened.is_set() or mode == 'no-ssh'):
            raise ConnectionRefusedError
        self.server = LoopbackServer(self.key, self.password)
        self.server.replies[state.PROBE] = (
            f'FOUND {state.P}\nFOUND {state.D}\nFOUND {state.P}/enabled\nFOUND {state.MANIFEST}\n'
            f'FOUND {state.LOCK}\nOWNED\nSTATE PATCH_SESSION_RUNNING\nPROCESSES\n'
            f'123 {state.P}/ram_patch --apply-enabled-identity plan\n').encode()
        self.server.replies['tail -40 '+state.R+'/patch.log'] = (
            b'APPLY NBTMediaMainApp bytes=1 OK\nAPPLY libNmeAvrcp.so bytes=88 OK\n'
            b'PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK\n')
        self.stack.callback(self.server.close)
        return socket.create_connection(('127.0.0.1', self.server.port), timeout)

    def test_menu_from_vehicle_selection_to_live_status_over_ssh(self):
        self.peer('closed')
        with patch.object(nbt, 'DATA', self.folder), patch.object(state, 'DATA', self.folder), \
                patch('builtins.input', side_effect=['', '0']), \
                patch('nbt.manage.disable') as disable, patch('nbt.run.main') as apply:
            nbt.menu(host.Settings())
        self.assertEqual(self.server.server.auth_count, 1)
        self.assertIn('Обе части RAM-патча активны', self.output.getvalue())
        self.assertIn('2. Откатить патч', self.output.getvalue())
        self.assertNotIn('Применить RAM-патч и проверить звук', self.output.getvalue())
        self.prompt.assert_not_called()
        disable.assert_not_called()
        apply.assert_not_called()

    def test_first_pair_enrolls_only_after_confirmation_and_auto_login(self):
        self.peer('open')
        self.known.unlink()
        with patch('builtins.input', return_value='1') as confirm:
            self.session.connect(first_use=True)
        confirm.assert_called_once()
        self.prompt.assert_not_called()
        self.assertEqual(self.server.server.auth_count, 1)
        self.assertTrue(paramiko.HostKeys(str(self.known)).check(HEAD, self.key))

    def test_declined_pair_does_not_read_or_send_local_password(self):
        self.peer('open')
        self.known.unlink()
        with patch('builtins.input', return_value='0'), patch.object(ssh_transport, 'ssh_password') as read_password:
            with self.assertRaisesRegex(RuntimeError, 'не принят'):
                self.session.connect(first_use=True)
        read_password.assert_not_called()
        self.assertEqual(self.server.server.auth_count, 0)
        self.assertFalse(self.known.exists())

    def test_missing_ssh_resource_never_uses_fallback_or_plaintext(self):
        self.peer('open')
        self.credential.unlink()
        (self.folder/'nbt-ssh-password').write_text('legacy')
        with self.assertRaisesRegex(RuntimeError, 'файл доступа'):
            self.session.connect()
        self.prompt.assert_not_called()
        self.assertEqual(self.server.server.auth_count, 0)

    def test_embedded_password_not_used_with_custom_user_port_or_direct_host(self):
        self.prompt.return_value = 'manual'
        for settings, vehicle in [(host.Settings(user='other'), CAR), (host.Settings(port=2222), CAR),
                                  (host.Settings(host='127.0.0.1'), None)]:
            self.assertEqual(ssh_transport.ssh_password(settings, vehicle), 'manual')
        self.assertEqual(self.prompt.call_count, 3)

    def test_invalid_local_password_never_sent(self):
        self.peer('open')
        self.credential.write_bytes(vault.seal(vault.SSH, b'bad\x00credential'))
        with self.assertRaisesRegex(RuntimeError, 'Некорректный'):
            self.session.connect()
        self.prompt.assert_not_called()
        self.assertEqual(self.server.server.auth_count, 0)

    def test_encrypted_records_use_random_nonces_and_distinct_purposes(self):
        self.assertNotEqual(vault.seal(vault.SSH, self.password.encode()), self.credential.read_bytes())
        self.assertEqual(vault.load(vault.SSH), self.password.encode())
        self.credential.write_bytes(self.access.read_bytes())
        with self.assertRaisesRegex(RuntimeError, 'расшифровать'):
            vault.load(vault.SSH)

    def test_modified_access_record_blocks_activation_before_challenge(self):
        self.peer('closed')
        data = bytearray(self.access.read_bytes())
        data[-1] ^= 1
        self.access.write_bytes(data)
        with self.assertRaisesRegex(RuntimeError, 'расшифровать'):
            self.session.connect()
        self.assertEqual(len(self.gateway.requests), 2)
        self.prompt.assert_not_called()

    def test_modified_ciphertext_blocks_login_without_fallback(self):
        self.peer('open')
        blob = bytearray(self.credential.read_bytes())
        blob[-1] ^= 1
        self.credential.write_bytes(blob)
        with self.assertRaisesRegex(RuntimeError, 'расшифровать'):
            self.session.connect()
        self.assertEqual(self.server.server.auth_count, 0)
        self.prompt.assert_not_called()

    def test_no_user_profile_or_key_file_needed(self):
        self.peer('closed')
        with patch('pathlib.Path.home', side_effect=AssertionError('Unexpected profile lookup')):
            self.session.connect()
        self.prompt.assert_not_called()
        self.assertEqual(self.server.server.auth_count, 1)
        self.assertFalse((self.folder/'access.key').exists())

    def test_truncated_or_oversized_record_refused(self):
        for blob in (b'', vault.MAGIC, vault.MAGIC + bytes(5000)):
            self.access.write_bytes(blob)
            with self.assertRaisesRegex(RuntimeError, 'формат'):
                vault.load(vault.ENET)

    def test_ssh_record_only_decrypted_after_pin_check(self):
        self.peer('closed')
        self.pin(self.other)
        with patch.object(vault, 'load', wraps=vault.load) as load:
            with self.assertRaisesRegex(RuntimeError, 'изменился'):
                self.session.connect(first_use=True)
        load.assert_called_once_with(vault.ENET)
        self.assertEqual(self.server.server.auth_count, 0)

    def test_closed_without_activation_resource_stops_before_access(self):
        self.peer('closed')
        self.access.unlink()
        with self.assertRaisesRegex(RuntimeError, 'файл доступа'):
            self.session.connect()
        self.assertEqual(len(self.gateway.requests), 2)
        self.prompt.assert_not_called()

    def test_reconnect_refuses_a_different_vehicle(self):
        self.peer('open')
        self.session.connect()
        other = enet.Vehicle(NIC, CAR.gateway, 'WBA00000000000002')
        with patch('enet.scan', return_value=[other]), self.assertRaisesRegex(RuntimeError, 'не найден'):
            self.session.reconnect()
        self.assertEqual(self.attempts, 1)
        self.prompt.assert_not_called()

    def test_open_ssh_skips_activation_and_access_resource(self):
        self.peer('open')
        self.access.unlink()
        self.session.connect()
        self.assertEqual(len(self.gateway.requests), 2)
        self.assertEqual(self.server.server.auth_count, 1)
        self.assertEqual(self.session.identity['host'], HEAD)

    def test_activation_login_and_reconnect_after_reboot(self):
        self.peer('closed')
        self.session.connect()
        self.assertEqual(len(self.gateway.requests), 9)
        self.assertTrue(self.gateway.opened.is_set())
        self.assertEqual(self.server.server.auth_count, 1)
        self.assertIn('Вход по SSH подтверждён', self.output.getvalue())
        self.server.close()
        self.peer('closed')
        self.session.reconnect()
        self.assertEqual(len(self.gateway.requests), 9)
        self.assertEqual(self.server.server.auth_count, 1)
        self.prompt.assert_not_called()

    def test_denied_no_retry(self):
        self.peer('denied')
        with self.assertRaisesRegex(RuntimeError, 'NRC 0x33'):
            self.session.connect()
        self.assertEqual(len(self.gateway.requests), 9)
        self.prompt.assert_not_called()

    def test_activation_ack_is_not_login(self):
        self.peer('no-ssh')
        with patch.object(enet, 'SSH_WAIT', .05), self.assertRaisesRegex(RuntimeError, 'тайм-аут'):
            self.session.connect()
        self.assertTrue(self.gateway.opened.is_set())
        self.assertEqual(len(self.gateway.requests), 9)
        self.assertNotIn('Вход по SSH подтверждён', self.output.getvalue())
        self.prompt.assert_not_called()

    def test_diagnostic_drop_and_timeout(self):
        for mode, msg in [('drop', 'прервана'), ('stall', 'тайм-аут')]:
            self.peer(mode)
            with patch.object(enet, 'REQUEST_TIMEOUT', .1), self.assertRaisesRegex(RuntimeError, msg):
                self.session.connect()
            self.assertEqual(self.attempts, 0)

    def test_no_activation_on_network_errors(self):
        for mode, msg in [('unreachable', 'прервана'), ('timeout', 'тайм-аут')]:
            self.peer(mode)
            with self.assertRaisesRegex(RuntimeError, msg):
                self.session.connect()
            self.assertEqual(len(self.gateway.requests), 2)

    def test_wrong_password_after_activation(self):
        self.peer('closed')
        self.credential.write_bytes(vault.seal(vault.SSH, b'wrong'))
        with self.assertRaisesRegex(RuntimeError, 'пароль'):
            self.session.connect()
        self.assertEqual(self.server.server.auth_count, 1)
        self.assertEqual(len(self.gateway.requests), 9)
        self.assertNotIn('Вход по SSH подтверждён', self.output.getvalue())
        self.prompt.assert_not_called()

    def test_changed_key_before_password(self):
        self.peer('open')
        self.pin(self.other)
        before = self.known.read_bytes()
        with patch.object(ssh_transport, 'ssh_password') as read_password, self.assertRaisesRegex(RuntimeError, 'изменился'):
            self.session.connect(first_use=True)
        read_password.assert_not_called()
        self.prompt.assert_not_called()
        self.assertEqual(self.server.server.auth_count, 0)
        self.assertEqual(self.known.read_bytes(), before)
        self.assertEqual(len(self.gateway.requests), 2)

    def test_evo_and_unknown_refused_before_ssh(self):
        for mode, msg in [('evo', 'EVO'), ('unknown', 'BTLD')]:
            self.peer(mode)
            with self.assertRaisesRegex(RuntimeError, msg):
                self.session.connect()
            self.assertEqual(len(self.gateway.requests), 1)
        self.assertEqual(self.attempts, 0)

    def test_wrong_head_pin(self):
        self.peer('open')
        self.session.settings = host.Settings(host='192.0.2.33')
        with self.assertRaisesRegex(RuntimeError, '--host'):
            self.session.connect()
        self.assertEqual(self.attempts, 0)


class DiscoveryAndMenuTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.object(state, 'DATA', self.folder))
        self.stack.enter_context(patch.object(nbt, 'DATA', self.folder))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def test_mac_active_wired_only(self):
        ports = 'Hardware Port: USB Gigabit Ethernet\nDevice: en8\nHardware Port: Wi-Fi\nDevice: en1'
        config = 'en8: flags\n inet 192.0.2.4 netmask 0xffffff00\n status: active\nen1: flags\n inet 192.0.2.8 netmask 0xffffff00\n status: active'
        with patch('socket.if_nametoindex', return_value=7):
            self.assertEqual(host.mac_interfaces(ports, config), [host.Adapter('en8', NIC.ip, 24, 7)])
            self.assertEqual(host.mac_interfaces(ports, config.replace('active', 'inactive')), [])

    def test_windows_bound_interface_and_source(self):
        sock = MagicMock()
        with patch('host.sys.platform', 'win32'):
            NIC.bind(sock)
        self.assertEqual(sock.setsockopt.call_args.args[-1], b'\0\0\0\7')
        sock.bind.assert_called_once_with((NIC.ip, 0))

    def test_scan_two_adapters_deduplicate_ignore_invalid_and_select(self):
        other = host.Adapter('USB LAN', '192.0.2.9', 24, 8)
        reply = frame(17, b'DIAGADR10BMWVIN'+CAR.vin.encode())
        self.assertIsNone(enet.identify_reply(reply[:-1]))
        self.assertEqual(enet.identify_reply(frame(17, b'DIAGADR10')), '')
        socks = [MagicMock(), MagicMock()]
        for sock in socks:
            sock.__enter__.return_value = sock
            sock.recvfrom.side_effect = [(reply, (CAR.gateway, port)) for port in (42, 6811, 6811)]
        ready = iter([socks, socks, socks])
        with patch('host.wired_interfaces', return_value=[NIC, other]), patch('socket.socket', side_effect=socks), \
                patch('enet.select.select', side_effect=lambda *a: (next(ready, []), [], [])), \
                patch('enet.SCAN_WINDOW', .02), patch('host.sys.platform', 'win32'):
            vehicles = enet.scan(host.Settings())
        self.assertEqual(vehicles, [CAR, enet.Vehicle(other, CAR.gateway, CAR.vin)])
        for sock, adapter in zip(socks, (NIC, other)):
            sock.bind.assert_called_once_with((adapter.ip, 0))
            self.assertEqual(sock.sendto.call_args.args, (frame(17, b''), ('192.0.2.255', 6811)))
        with patch('builtins.input', side_effect=['', '2']):
            self.assertEqual(enet.choose(vehicles), vehicles[1])
        with patch('builtins.input', return_value='q'):
            self.assertIsNone(enet.choose(vehicles))

    def test_doctor_help_and_scan_never_open_ssh(self):
        with patch('enet.scan', return_value=[CAR]) as scan, patch('host.wired_interfaces', return_value=[NIC]), \
                patch('enet.open_ssh') as opening, patch('run.Session.connect') as connect, patch('nbt.verify_bundle.main'):
            nbt.doctor(host.Settings())
            with self.assertRaises(SystemExit):
                nbt.parser().parse_args(['--help'])
            scan.assert_not_called()
            nbt.dispatch(nbt.parser().parse_args(['scan']), host.Settings())
            opening.assert_not_called()
            connect.assert_not_called()

    def test_enter_selects_and_reuses_one_verified_session_for_action(self):
        with patch('enet.scan', return_value=[CAR]), patch('nbt.run.Session') as factory, \
                patch('nbt.manage.audit_bundle'), patch('nbt.manage.main') as action, \
                patch('builtins.input', side_effect=['', '2', '1', '0']):
            session = factory.return_value.__enter__.return_value
            session.vehicle = CAR
            session.identity = {'host': HEAD}
            session.call.return_value.stdout = f'FOUND {state.P}/enabled\nOWNED\n'.encode() + b'PROCESSES\n1 init\n'
            nbt.menu(host.Settings())
            session.connect.assert_called_once_with(first_use=True, vehicle=CAR)
            action.assert_called_once_with(['disable'], settings=session.settings, connected=session)

    def test_invalid_confirmation_reprompts_before_accepting_a_digit(self):
        for choice, accepted in [('0', False), ('1', True)]:
            answers = ['', 'да', 'нет', 'yes', 'no', '01', '2', '  '+choice+'  ']
            with self.subTest(choice=choice), patch('builtins.input', side_effect=answers) as ask:
                self.assertIs(host.confirm('Продолжить?'), accepted)
                self.assertEqual(ask.call_count, len(answers))
                self.assertIn('1 — да, 0 — нет', ask.call_args.args[0])

    def test_declined_menu_action_returns_to_menu_without_writes(self):
        session = MagicMock(vehicle=CAR, identity={'host': HEAD})
        session.call.return_value.stdout = f'FOUND {state.P}/enabled\nOWNED\n'.encode() + b'PROCESSES\n1 init\n'
        with patch('builtins.input', side_effect=['2', '', 'да', '0', '0']), \
                patch('nbt.run.main') as run_action, patch('nbt.manage.main') as autostart:
            self.assertEqual(nbt.vehicle_menu(session), '0')
            run_action.assert_not_called()
            autostart.assert_not_called()

    def test_clean_car_reports_technical_reason_without_playback_prompt(self):
        from fixtures import audio_image, timer_image
        session = MagicMock(vehicle=CAR, identity={'host': HEAD})
        session.call.return_value.stdout = b'PROCESSES\n1 init\n'
        session.pull.side_effect = [audio_image(), timer_image().replace(b'PlayStateMonitor', b'XlayStateMonitor')]
        with patch('builtins.input', side_effect=['1', '0']) as ask, patch('nbt.manage.audit_bundle'), \
                patch('nbt.manage.main') as install, patch('nbt.run.main') as run_test, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            nbt.vehicle_menu(session)
        self.assertEqual(ask.call_count, 2)
        for label in ('1. Поставить патч', '2. Откатить патч (недоступно)',
                      'Отчёт для поддержки', 'отсутствует PlayStateMonitor'):
            self.assertIn(label, out.getvalue())
        install.assert_not_called()
        run_test.assert_not_called()

    def test_disconnect_while_reading_status_discards_pending_action(self):
        state = ('Автозапуск включён.', [('Откатить', 'autostart disable')])
        for replies, answers in [
                ([ssh_transport.SessionLost(), state], ['0']),
                ([state, ssh_transport.SessionLost(), state], ['2', '1', '0'])]:
            with self.subTest(answers=answers):
                session = MagicMock(vehicle=CAR, identity={'host': HEAD})
                with patch('nbt.inspect_patch', side_effect=replies), \
                        patch('builtins.input', side_effect=answers), patch('nbt.manage.main') as action:
                    self.assertEqual(nbt.vehicle_menu(session), '0')
                session.reconnect.assert_called_once_with()
                action.assert_not_called()

    def test_sound_result_controls_install_option_even_after_earlier_success(self):
        session = MagicMock(identity={'host': HEAD})
        session.call.return_value.stdout = b'PROCESSES\n1 init\n'
        for answer in ('1', '0'):
            folder = self.folder/('test-first' if answer == '1' else 'test-second')
            folder.mkdir()
            plan = [{'module': 'NBTMediaMainApp'}, {'module': 'libNmeAvrcp.so'}]
            (folder/'plan.json').write_text(json.dumps(plan))
            with patch('builtins.input', side_effect=['', answer]):
                run.record_sound_result(folder)
            self.assertEqual((folder/'observation.txt').read_text().strip(), answer)
            actions = [command for title, command in state.inspect_patch(session)[1]]
            self.assertEqual('autostart install' in actions, answer == '1')
            (folder/'plan.json').write_text(json.dumps(plan[1:]))
            self.assertNotIn('autostart install', [cmd for _, cmd in state.inspect_patch(session)[1]])

    def test_no_write_on_cancel_or_state_change(self):
        session = MagicMock(vehicle=CAR, identity={'host': HEAD})
        clean = f'FOUND {state.P}/enabled\nOWNED\nPROCESSES\n1 init\n'.encode()
        busy = ('FOUND '+state.LOCK+'/stop\n').encode()+clean
        session.call.side_effect = [MagicMock(stdout=val) for val in (clean, clean, busy, busy)]
        with patch('builtins.input', side_effect=['2', '0', '2', '1', '0']), patch('nbt.manage.main') as action:
            nbt.vehicle_menu(session)
            action.assert_not_called()

    def test_active_disabled_foreign_stale_and_manual_states(self):
        session = MagicMock(identity={'host': HEAD})
        def inspect(files, owned=True, log=b'', process='1 init'):
            markers = ''.join('FOUND '+file+'\n' for file in files)
            markers += ('OWNED\n' if owned else '')+'STATE PATCH_SESSION_RUNNING\nPROCESSES\n'+process
            session.call.side_effect = [MagicMock(stdout=markers.encode()), MagicMock(stdout=log, returncode=0)]
            return state.inspect_patch(session)
        active = [state.P, state.D, state.P+'/enabled', state.MANIFEST, state.LOCK]
        log = b'APPLY NBTMediaMainApp bytes=1 OK\nAPPLY libNmeAvrcp.so bytes=88 OK\nPATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK'
        writer = state.P+'/ram_patch --apply-enabled-identity plan'
        text, actions = inspect(active, log=log, process=writer)
        self.assertIn('обе части', text.lower())
        self.assertEqual(actions[0][1], 'autostart disable')
        self.assertIn('не подтверждена', inspect(active, log=log)[0])
        self.assertIn('не подтверждена', inspect(active, log=log+b'\nALL_ORIGINAL_BYTES_RESTORED', process=writer)[0])
        self.assertEqual(inspect(active, owned=False)[1], [])
        self.assertEqual(inspect([state.LOCK], owned=False)[1], [])
        self.assertEqual(inspect([state.P, state.D, state.MANIFEST+'.disabled'])[1][0][1], 'autostart update')
        recovery = dict(remote='/fs/ram3/nbt-ram-test-1', identity=session.identity)
        (self.folder/'active-session.json').write_text(json.dumps(recovery))
        self.assertEqual(inspect([state.LOCK], owned=False)[1][0][1], 'rollback')
        session.identity = {'host': 'other'}
        self.assertEqual(inspect([], owned=False)[1], [])

    def test_operation_session_restores_scope_and_does_not_replay(self):
        session = MagicMock(folder=self.folder, remote='old', identity={'host': HEAD})
        folder = self.folder/'auto-disable-abc'
        folder.mkdir()
        with self.assertRaises(TimeoutError):
            with run.operation_session(folder, host.Settings(), session) as scoped:
                self.assertEqual(scoped.remote, '/fs/ram3/nbt-ram-auto-disable-abc')
                raise TimeoutError
        self.assertEqual(session.remote, 'old')
        session.connect.assert_not_called()
        session.close.assert_not_called()
        self.assertEqual(json.loads((folder/'connection.json').read_text()), session.identity)
