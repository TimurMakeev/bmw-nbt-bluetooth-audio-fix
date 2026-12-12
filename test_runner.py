"""Offline recovery protocol tests, without a network or vehicle."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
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

class TraceTests(unittest.TestCase):
    def test_only_transient_control_open_failure_is_retried(self):
        missing = subprocess.CompletedProcess('trace', 1, b'', b'open avrcp control: No such file or directory\n')
        denied = subprocess.CompletedProcess('trace', 1, b'', b'open avrcp control: Permission denied\n')
        ok = subprocess.CompletedProcess('trace', 0, b'completed\n', b'')
        for replies, succeeds in [([missing, ok], True), ([missing]*3, False), ([denied], False)]:
            with self.subTest(replies=replies), tempfile.TemporaryDirectory() as tmp, patch('run.time.sleep') as wait:
                session = Mock(remote='/trace-test')
                session.call.side_effect = replies
                if succeeds:
                    run.trace_capture(session, Path(tmp), 'patched')
                else:
                    with self.assertRaises(RuntimeError):
                        run.trace_capture(session, Path(tmp), 'patched')
                self.assertEqual(wait.call_count, len(replies)-1)
                self.assertEqual([call.args[0] for call in session.call.call_args_list],
                                 ['/trace-test/status_trace 60']*len(replies))
                self.assertEqual((Path(tmp)/'patched-status.log').read_bytes(), replies[-1].stdout+replies[-1].stderr)


class LivePlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.session = Mock(remote='/test')
        self.missing = subprocess.CompletedProcess('check', 2, b'',
            b'libNmeAvrcp.so: expected one live mapping, found 0\nPREFLIGHT_FAILED_NO_CHANGES\n')
        self.ok = subprocess.CompletedProcess('check', 0, b'CHECK_OK_NO_CHANGES\n', b'')

    def test_ready_after_playback_starts(self):
        self.session.call.side_effect = [self.missing, self.ok]
        with patch('run.confirm', return_value=True):
            self.assertTrue(run.check_live_plan(self.session, self.folder, interactive=True))
        self.assertEqual(self.session.call.call_count, 2)
        self.assertEqual(self.session.call.call_args_list[0], self.session.call.call_args_list[1])
        self.assertEqual((self.folder/'live-check-first.log').read_bytes(), self.missing.stderr)
        self.assertEqual((self.folder/'live-check.log').read_bytes(), self.ok.stdout)

    def test_still_missing_or_noninteractive(self):
        for interactive in (True, False):
            self.session.reset_mock()
            self.session.call.return_value = self.missing
            with patch('run.confirm', return_value=True) as ask, self.assertRaisesRegex(RuntimeError, 'не нашла'):
                run.check_live_plan(self.session, self.folder, interactive)
            self.assertEqual(ask.call_count, int(interactive))
            self.assertEqual(self.session.call.call_count, 2 if interactive else 1)
            self.session.log.assert_called_once_with('slog-preflight.txt', 'sloginfo')

    def test_cancel_before_retry(self):
        self.session.call.return_value = self.missing
        with patch('run.confirm', return_value=False):
            self.assertFalse(run.check_live_plan(self.session, self.folder, interactive=True))
        self.session.call.assert_called_once()

    def test_unload_diagnostic_uses_latest_io_nme_module_event(self):
        slog = self.folder/'slog-preflight.txt'
        unload = b'io-nme L2 Z0 T02 NmeClassDLL Unload(NmeAvrcp)\n'
        connected = b'MARKER BT-ServiceConnect(A2DP)_ok\n'
        active = b'io-nme L2 Z4 T07 NmeAVRCP received bytes/sec: 100\n'
        for data, unloaded in ((active + unload + connected, True),
                               (unload + active, False), (connected, False)):
            with self.subTest(data=data):
                slog.write_bytes(data)
                self.session.call.return_value = self.missing
                with self.assertRaises(RuntimeError) as error:
                    run.check_live_plan(self.session, self.folder, interactive=False)
                self.assertEqual('о выгрузке модуля' in str(error.exception), unloaded)

    def test_other_failures_do_not_retry(self):
        for result in (subprocess.CompletedProcess('check', 2, b'', self.missing.stderr.replace(b'found 0', b'found 2')),
                       subprocess.CompletedProcess('check', 2, b'', b'CONTEXT_MISMATCH\n'),
                       subprocess.CompletedProcess('check', 0, b'', b'')):
            self.session.reset_mock()
            self.session.call.return_value = result
            with patch('run.confirm') as ask, self.assertRaisesRegex(RuntimeError, 'Проверка памяти'):
                run.check_live_plan(self.session, self.folder, interactive=True)
            ask.assert_not_called()
            self.session.call.assert_called_once()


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
