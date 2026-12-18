"""Portable menu-to-package checks. No transport or vehicle is required."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import manage  # Places the project root on sys.path in standalone discovery.
from autostart import features as f
import patch_state as state
import run


class ComponentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.session = MagicMock(folder=self.folder, remote='previous', identity={'host':'fake'})
        self.route = (b'client',b'12 3 /opt/fixture\n')
        for mock in (patch.object(run,'DATA',self.folder), patch.object(state,'DATA',self.folder),
                     patch('builtins.input',side_effect=AssertionError('unexpected prompt'))):
            mock.start()
            self.addCleanup(mock.stop)

    def test_menu_transitions_without_any_test_records(self):
        audio, mic, both = frozenset(['audio']), frozenset(['mic']), frozenset(['audio','mic'])
        empty = frozenset()
        for before, change, key, after, operation in (
            (empty,'install','audio',audio,'install'),(empty,'install','mic',mic,'install'),
            (audio,'install','mic',both,'update'),(mic,'install','audio',both,'update'),
            (both,'rollback','mic',audio,'update'),(both,'rollback','audio',mic,'update'),
            (audio,'rollback','audio',empty,'disable'),(mic,'rollback','mic',empty,'disable'),
        ):
            self.session.reset_mock()
            views=[state.Components('',before,bool(before)),state.Components('',after,True,autostart=bool(after))]
            with self.subTest(key=key,before=before), patch.object(state,'components',side_effect=views), \
                    patch.object(f,'microphone',return_value=self.route) as route, \
                    patch.object(f.m,'firmware_plan',return_value=['record']), \
                    patch.object(f.m,'install') as install, patch.object(f.m,'disable') as disable, \
                    patch.object(f.update,'update') as update:
                f.apply(self.session,change,key)
                self.assertEqual((install.called,update.called,disable.called),
                                 tuple(op==operation for op in ('install','update','disable')))
                self.assertEqual(route.called,'mic' in after)
                if update.called:
                    self.assertEqual(update.call_args.kwargs['selected'],after)
                if install.called:
                    self.assertTrue(install.call_args.kwargs['direct'])
                    self.assertEqual(self.session.pull.call_count,2 if key=='audio' else 0)
                self.assertEqual(self.session.remote,'previous')

    def test_unknown_phone_stack_refuses_before_writes(self):
        with patch.object(state,'components',return_value=state.Components('')), \
                patch.object(f.m,'pull_exact',return_value=b'unknown'), self.assertRaisesRegex(RuntimeError,'не поддерживается'):
            f.apply(self.session,'install','mic')
        self.session.upload.assert_not_called()
        self.session.pull.assert_not_called()

    def test_mic_only_package_does_not_read_audio_or_include_an_audio_plan(self):
        files, paths=f.m.package(self.folder,[],self.folder/'stage',{},route=self.route)
        self.assertFalse(paths)
        self.assertEqual(files['runtime/features'],b'mic\n')
        self.assertEqual(files['runtime/plan.txt'],b'NBT_RAM_PATCH_V2\n')
        self.assertEqual(files['runtime/route_iphone'],self.route[0])
        entries=f.update.manifest_entries(files['runtime/package.cksum'])
        self.assertIn(f.m.P+'/route.cksum',entries)
        self.assertIn(f.m.P+'/features',entries)

    def test_status_accepts_legacy_and_separate_packages(self):
        for mode,audio,mic,off,expected in [
             ('',True,True,False,{'audio','mic'}), ('',True,True,True,{'audio'}),
             ('mic',False,True,False,{'mic'}), ('audio',True,False,False,{'audio'}),
             ('audio+mic',True,True,False,{'audio','mic'})]:
            lines=['OWNED','FOUND '+state.P+'/enabled','FOUND '+state.MANIFEST]
            if mode:lines.append('FEATURES '+mode)
            if audio:lines.append('AUDIO_MODULE')
            if mic:lines.extend(['FOUND '+state.P+'/route_iphone','FOUND '+state.P+'/route.cksum'])
            if off:lines.append('FOUND '+state.P+'/route.disabled')
            self.session.call.return_value.stdout='\n'.join(lines+['PROCESSES','1 init']).encode()
            self.assertEqual(state.components(self.session).enabled,expected)

    def test_no_bluetooth_is_normal_startup(self):
        self.session.call.side_effect=[MagicMock(),MagicMock(stdout=b'WAITING_FOR_MEDIA\n'),MagicMock(returncode=0)]
        f.m.start_services(self.session, True, False)
        self.assertEqual(self.session.call.call_count,3)
