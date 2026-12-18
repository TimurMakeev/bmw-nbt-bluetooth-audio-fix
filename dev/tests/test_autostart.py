"""Execute installation/boot/disable scripts on an isolated local filesystem.
QNX procfs and HMI factory are not emulated by these tests.
"""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from autostart import manage
from unittest.mock import patch

HERE=Path(__file__).resolve().parents[2] / 'app' / 'autostart'
P=manage.P
D=manage.D

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.p=Path(self.tmp.name)
        old,lib=b'synthetic main',b'synthetic library'
        self.mocks=[patch.object(manage,'unpack',side_effect=lambda b:b),
                    patch.object(manage,'timer_plan',return_value=dict(module='NBTMediaMainApp',va=1,index=0,replacement='c3',context='e9')),
                    patch.object(manage,'audio_plan',return_value=dict(module='libNmeAvrcp.so',va=2,index=0,replacement='90',context='90'))]
        for m in self.mocks:m.start();self.addCleanup(m.stop)
        (self.p/'NBTMediaMainApp').write_bytes(old);(self.p/'libNmeAvrcp.so').write_bytes(lib)
        manage.write_plan([manage.timer_plan(old),manage.audio_plan(lib)],self.p)
        (self.p/'tested-payload-sha256.json').write_text(json.dumps({'ram_patch.experimental':manage.sha((manage.KIT/'ram_patch.experimental').read_bytes())}))
        (self.p/'patch.log').write_text('APPLY NBTMediaMainApp bytes=1 OK\nAPPLY libNmeAvrcp.so bytes=88 OK\nPATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK\n')
        (self.p/'selftest.log').write_text('SELFTEST_OK\n');(self.p/'observation.txt').write_text('TEST FIXTURE, NOT A CAR TEST')
    def tearDown(self):self.tmp.cleanup()
    def test_matching_test_plan_accepted(self):
        folder,records=manage.tested_session(self.p);self.assertEqual(folder,self.p.resolve());self.assertEqual(len(records),2)
    def repaired_receipt(self):
        current=manage.sha((manage.KIT/'ram_patch.experimental').read_bytes())
        (self.p/'selftest.log').write_text('SELFTEST_FAILED_NO_MEDIA_CHANGES\n')
        (self.p/'tested-payload-sha256.json').write_text('{"ram_patch.experimental":"old"}')
        (self.p/'selftest-repaired.log').write_text('SELFTEST_OK\n')
        (self.p/'applied-payload-sha256.json').write_text(json.dumps({'ram_patch.experimental':current}))
        receipt={'ram_helper_sha256':current,'selftest_log':'selftest-repaired.log','live_apply_log':'patch.log'}
        (self.p/'runtime-receipt.json').write_text(json.dumps(receipt))
        return receipt
    def test_repaired_helper_receipt_preserves_initial_failure(self):
        self.repaired_receipt();manage.tested_session(self.p)
        self.assertIn('SELFTEST_FAILED',(self.p/'selftest.log').read_text())
    def test_repaired_receipt_hash_disagreement_refused(self):
        receipt=self.repaired_receipt();receipt['ram_helper_sha256']='other'
        (self.p/'runtime-receipt.json').write_text(json.dumps(receipt))
        with self.assertRaisesRegex(ValueError,'расходятся'):manage.tested_session(self.p)
    def test_repaired_receipt_cannot_reference_external_log(self):
        receipt=self.repaired_receipt();receipt['selftest_log']='../selftest.log'
        (self.p/'runtime-receipt.json').write_text(json.dumps(receipt))
        with self.assertRaisesRegex(ValueError,'пути'):manage.tested_session(self.p)
    def test_changed_helper_rejected(self):
        (self.p/'tested-payload-sha256.json').write_text('{"ram_patch.experimental":"old"}')
        with self.assertRaisesRegex(ValueError,'изменился после теста'):manage.tested_session(self.p)
    def test_missing_observation_rejected(self):
        (self.p/'observation.txt').write_text('')
        with self.assertRaisesRegex(ValueError,'не подтверждён'):manage.tested_session(self.p)
    def test_numeric_sound_result_is_required_for_new_sessions(self):
        observation = self.p/'observation.txt'
        for answer in ('0', 'нет', 'no'):
            observation.write_text(answer+'\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'не подтверждён'):
                manage.tested_session(self.p)
        observation.write_text('1\n', encoding='utf-8')
        self.assertEqual(manage.tested_session(self.p)[0], self.p.resolve())

    def test_audio_only_requires_matching_firmware_log_and_vehicle(self):
        manage.timer_plan.side_effect=manage.MissingPlayStateMonitor('absent')
        manage.write_plan([manage.audio_plan(b'lib')],self.p)
        (self.p/'vehicle-suffix.txt').write_text('G123456')
        (self.p/'live-check.log').write_text('CHECK_OK_NO_CHANGES\n')
        with self.assertRaisesRegex(ValueError,'Журнал'):
            manage.tested_session(self.p)
        (self.p/'patch.log').write_text('APPLY libNmeAvrcp.so bytes=88 OK\nPATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK\n')
        folder, records=manage.tested_session(self.p)
        self.assertEqual([x['module'] for x in records],['libNmeAvrcp.so'])
        with self.assertRaisesRegex(RuntimeError,'VIN'):
            manage.install(None,folder,records,None,None)
        (self.p/'live-check.log').write_text('PREFLIGHT_FAILED_NO_CHANGES')
        with self.assertRaisesRegex(ValueError,'памяти'):
            manage.tested_session(self.p)

    def test_audio_only_plan_rejected(self):
        p=self.p/'plan.json';p.write_text(json.dumps(json.loads(p.read_text())[1:]))
        with self.assertRaisesRegex(ValueError,'both'):manage.tested_session(self.p)

if __name__=='__main__':unittest.main(verbosity=2)
