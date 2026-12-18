"""Host portability and CLI routing; never connect to a vehicle."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import host
import nbt
import run
from fixtures import audio_image, timer_image
from prepare import audio_plan, timer_plan, write_plan


class HostTests(unittest.TestCase):
    def test_posix_checksum_known_vectors(self):
        self.assertEqual(host.crc(b''), [b'4294967295', b'0'])
        self.assertEqual(host.crc(b'abc'), [b'1219131554', b'3'])
        if shutil.which('cksum'):
            for data in (b'a\r\nb\x00', bytes(range(256))*257):
                reference = subprocess.run(['cksum'], input=data, capture_output=True, check=True).stdout.split()[:2]
                self.assertEqual(host.crc(data), reference)

    def test_settings_validate_and_never_accept_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'config.json'
            settings = host.Settings(host='169.254.1.2', port=2222, source_ip='169.254.1.3')
            settings.save(path)
            self.assertEqual(host.Settings.load(path), settings)
            path.write_text('{"password":"not-allowed"}')
            with self.assertRaises(ValueError): host.Settings.load(path)
        for kwargs in ({'host':'1.2.3.4;command'}, {'port':0}, {'port':True}, {'user':'root; command'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError): host.Settings(**kwargs)

    def test_windows_adapter_json_single_array_and_bom(self):
        row = dict(InterfaceAlias='Ethernet 2', IPAddress='169.254.2.3', PrefixLength=16, InterfaceIndex=3)
        for value in (row, [row]):
            self.assertEqual(host.windows_interfaces('\ufeff'+json.dumps(value)), [host.Adapter('Ethernet 2', '169.254.2.3', 16, 3)])
        self.assertEqual(host.windows_interfaces(''), [])
        row['PrefixLength'] = 32
        self.assertEqual(host.windows_interfaces(json.dumps(row)), [])

    def test_ambiguous_enet_refused_before_socket_creation(self):
        with patch.object(host, 'adapters', return_value=[('a','169.254.1.1'),('b','169.254.1.2')]), patch.object(host.socket, 'socket') as sock:
            with self.assertRaisesRegex(RuntimeError, 'несколько'):
                host.connection_socket(host.Settings())
            sock.assert_not_called()

    def test_explicit_source_binds_before_connect_and_uses_configured_target(self):
        with patch.object(host, 'adapters', return_value=[]), patch.object(host.socket, 'socket') as create:
            settings = host.Settings(host='169.254.1.2', port=2222, source_ip='169.254.1.3')
            sock, local = host.connection_socket(settings)
            sock.bind.assert_called_once_with(('169.254.1.3',0))
            sock.connect.assert_called_once_with(('169.254.1.2',2222))
            self.assertEqual(local, settings.source_ip)

    def test_plan_is_utf8_lf_on_every_platform(self):
        with tempfile.TemporaryDirectory(prefix='NBT test ') as tmp:
            write_plan([timer_plan(timer_image()), audio_plan(audio_image())], tmp)
            content = (Path(tmp)/'plan.txt').read_bytes()
            self.assertTrue(content.startswith(b'NBT_RAM_PATCH_V2\n'))
            self.assertNotIn(b'\r', content)


class CliTests(unittest.TestCase):
    def test_options_before_or_after_subcommand(self):
        with patch.object(nbt.Settings, 'load', return_value=host.Settings()):
            args = nbt.parser().parse_args(['--host','127.0.0.1','check','--port','2222'])
            settings = nbt.settings_for(args)
            self.assertEqual((settings.host,settings.port),('127.0.0.1',2222))

    def test_every_menu_action_parses(self):
        for _, command in nbt.MENU:
            self.assertEqual(nbt.parser().parse_args(command).command, command[0])

    def test_check_does_not_dispatch_apply(self):
        with patch.object(nbt.manage,'audit_bundle'), patch.object(nbt.run,'main') as action:
            nbt.dispatch(nbt.parser().parse_args(['check']),host.Settings())
            self.assertIn('--check-only',action.call_args.args[0])

    def test_test_options_forward_to_existing_guarded_runner(self):
        with patch.object(nbt.manage,'audit_bundle'), patch.object(nbt.run,'main') as action:
            nbt.dispatch(nbt.parser().parse_args(['test','--skip-baseline','--mode','audio']),host.Settings())
            self.assertEqual(action.call_args.args[0],['--mode','audio','--skip-baseline'])

    def test_disable_dispatches_persistent_disable_not_only_rollback(self):
        with patch.object(nbt.manage,'audit_bundle'), patch.object(nbt.manage,'main') as action:
            nbt.dispatch(nbt.parser().parse_args(['autostart','disable']),host.Settings())
            self.assertEqual(action.call_args.args[0],['disable'])

    def test_exit_menu_does_not_connect(self):
        with patch('builtins.input',return_value='0'), patch('enet.scan',return_value=[]), patch.object(nbt.run,'Session') as session:
            nbt.menu(host.Settings())
            session.assert_not_called()

    def test_rollback_to_different_host_refused_before_any_command(self):
        from test_runner import FakeSession
        with tempfile.TemporaryDirectory() as tmp, patch.object(run,'DATA',Path(tmp)):
            folder=Path(tmp)/'test-saved';folder.mkdir();(folder/'plan.txt').write_text('fixture')
            recovery=dict(folder=str(folder),remote='/fs/ram3/nbt-ram-test-old',identity={'host_key':'a'})
            session=FakeSession();session.identity={'host_key':'b'}
            with self.assertRaisesRegex(RuntimeError,'другому'):
                run.rollback(session,recovery,Path('helper'))
            self.assertEqual(session.calls,[])


if __name__ == '__main__': unittest.main(verbosity=2)
