"""Offline recovery protocol tests, without a network or vehicle."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import run
from fixtures import audio_image, timer_image
from prepare import MissingPlayStateMonitor, Unsupported


class AudioFallbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.files = {'NBTMediaMainApp': timer_image().replace(b'PlayStateMonitor', b'XlayStateMonitor'),
                      'libNmeAvrcp.so': audio_image(0xe9d9)}

    def test_requires_explicit_consent(self):
        for answer in ('0', '1'):
            with patch('builtins.input', side_effect=['', answer]) as prompt:
                records = run.plan_test(self.files, self.folder, 'both', False)
            self.assertEqual(prompt.call_count, 2)
            self.assertEqual([r['module'] for r in records], ['libNmeAvrcp.so'] if answer == '1' else [])

    def test_check_and_timer_never_offer_audio(self):
        with patch('run.confirm') as ask:
            for mode, check in [('both', True), ('timer', False)]:
                with self.assertRaises(MissingPlayStateMonitor):
                    run.plan_test(self.files, self.folder, mode, check)
            ask.assert_not_called()

    def test_other_failures_never_offer_audio(self):
        with patch('run.confirm') as ask:
            for app, lib in [(timer_image()+b'PlayStateMonitor\0', audio_image()),
                             (timer_image().replace(b'RequestPlay', b'RequestStop'), audio_image()),
                             (b'invalid', audio_image()),
                             (self.files['NBTMediaMainApp'], audio_image()*2)]:
                with self.assertRaises(Unsupported):
                    run.plan_test({'NBTMediaMainApp': app, 'libNmeAvrcp.so': lib}, self.folder, 'both', False)
            ask.assert_not_called()

    def test_supported_plans_keep_selected_mode(self):
        self.files['NBTMediaMainApp'] = timer_image()
        with patch('run.confirm') as ask:
            for mode, count in [('both', 2), ('audio', 1), ('timer', 1)]:
                self.assertEqual(len(run.plan_test(self.files, self.folder, mode, False)), count)
            ask.assert_not_called()

class FakeSession:
    def __init__(self):
        self.remote='/fs/ram3/nbt-ram-test-recovery'
        self.calls=[]
        self.bad_check=False
        self.fail_start=False
    def upload(self,path,name):self.calls.append('upload '+name)
    def call(self,cmd,**kw):
        self.calls.append(cmd)
        if ' --start ' in cmd:
            if self.fail_start:raise subprocess.TimeoutExpired(cmd,30)
            return subprocess.CompletedProcess(cmd,0,b'START_REQUESTED\n',b'')
        if cmd.startswith('cat '):
            return subprocess.CompletedProcess(cmd,0,b'PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK\n',b'')
        if cmd.startswith('test -d '):return subprocess.CompletedProcess(cmd,1,b'',b'')
        if ' --check ' in cmd:
            return subprocess.CompletedProcess(cmd,int(self.bad_check),
                b'CONTEXT_MISMATCH\n' if self.bad_check else b'CHECK_OK_NO_CHANGES\n',b'')
        return subprocess.CompletedProcess(cmd,0,b'STOP_REQUESTED\n',b'')

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.here=Path(self.tmp.name).resolve()
        self.folder=self.here/'test-saved';self.folder.mkdir()
        (self.folder/'plan.txt').write_text('fixture')
        self.session=FakeSession()
        self.recovery=dict(folder=str(self.folder),remote='/fs/ram3/nbt-ram-test-original')
        (self.here/'active-session.json').write_text(json.dumps(self.recovery))
        self.herepatch=patch.object(run,'DATA',self.here);self.herepatch.start()
    def tearDown(self):self.herepatch.stop();self.tmp.cleanup()
    def test_disconnect_during_start_keeps_recovery(self):
        self.session.fail_start=True
        with self.assertRaises(subprocess.TimeoutExpired):run.start_patch(self.session,self.folder)
        saved=json.loads((self.here/'active-session.json').read_text())
        self.assertEqual(saved['remote'],self.session.remote)
        self.assertFalse(any('--stop' in s for s in self.session.calls))
    def test_start_is_not_followed_by_automatic_stop(self):
        run.start_patch(self.session,self.folder)
        self.assertFalse(any('--stop' in s for s in self.session.calls))
        self.assertTrue((self.here/'active-session.json').exists())
    def test_rollback_checks_memory_before_clearing_recovery(self):
        run.rollback(self.session,self.recovery,Path('helper'))
        stop=next(i for i,s in enumerate(self.session.calls) if '--stop' in s)
        check=next(i for i,s in enumerate(self.session.calls) if '--check' in s)
        self.assertLess(stop,check)
        self.assertFalse((self.here/'active-session.json').exists())
    def test_failed_restore_keeps_recovery(self):
        self.session.bad_check=True
        with self.assertRaisesRegex(RuntimeError,'исходные байты проверить не удалось'):
            run.rollback(self.session,self.recovery,Path('helper'))
        self.assertTrue((self.here/'active-session.json').exists())
    def test_bad_remote_refused_without_commands(self):
        self.recovery['remote']='/fs/ram3/elsewhere; command'
        with self.assertRaisesRegex(RuntimeError,'Неожиданный путь'):
            run.rollback(self.session,self.recovery,Path('helper'))
        self.assertEqual(self.session.calls,[])

if __name__=='__main__':unittest.main(verbosity=2)
