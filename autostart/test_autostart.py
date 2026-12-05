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
import manage
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
P=manage.P
D=manage.D

@unittest.skipIf(os.name == 'nt', 'QNX shell scripts are exercised on macOS/Linux')
class ShellTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name).resolve();self.rw=self.root/'rw';self.ram=self.root/'ram'
        self.rw.mkdir();self.ram.mkdir()
        self.p=self.rw/'NbtBtAudioPatch';self.d=self.rw/'Plugins/NbtBtAudioPatch'
        self.stage=self.ram/'nbt-ram-auto-install-test';self.stage.mkdir()
        self.scripts={}
        for name in ('remote_install.sh','remote_disable.sh','boot.sh'):
            text=(HERE/name).read_text().replace('/var/opt/hmi/data/rw',str(self.rw)).replace('/fs/ram3',str(self.ram))
            text=text.replace('sleep 3','sleep 0.01').replace('sleep 1','sleep 0.01')
            script=self.root/name;script.write_text(text);self.scripts[name]=script
        self.helper=self.ram/'nbt-ram-auto-disable-test/ram_patch';self.helper.parent.mkdir()
        self.helper.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "'+str(self.root/'calls')+'"\n'
          'case "$1" in\n--check) test ! -f "'+str(self.root/'fail-check')+'";;\n'
          '--selftest) test ! -f "'+str(self.root/'fail-selftest')+'";;\n'
          '--apply-enabled) test -f "'+str(self.p/'enabled')+'";;\n--stop) true;;\nesac\n')
        self.helper.chmod(0o700)
        self.fsutil=self.helper.parent/'fs_util'
        self.fsutil.write_text('#!/bin/sh\ncase "$1" in sync) sync;; rmdir) rmdir "$2";; *) exit 2;; esac\n')
        self.fsutil.chmod(0o700)
    def tearDown(self):self.tmp.cleanup()
    def run_script(self,name,*args):
        return subprocess.run(['/bin/sh',str(self.scripts[name]),*map(str,args)],capture_output=True,text=True,timeout=8)
    def staged(self):
        runtime={n:b'x' for n in ('plan.txt','plan.json','vehicle.cksum','package.cksum','installation.json')}
        runtime.update({'owner.txt':manage.OWNER.encode(),'ram_patch':self.helper.read_bytes(),'boot.sh':self.scripts['boot.sh'].read_bytes(),
                        'fs_util':self.fsutil.read_bytes(),
                        'plugin.manifest.original':b'<manifest/>'})
        plugin={n:b'x' for n in manage.PLUGIN_FILES};plugin['NbtBtAudioPatch.manifest']=b'<manifest/>'
        files={**{'runtime/'+n:b for n,b in runtime.items()},**{'plugin/'+n:b for n,b in plugin.items()}}
        for name,data in files.items():
            path=self.stage/name;path.parent.mkdir(exist_ok=True);path.write_bytes(data)
            if name=='runtime/fs_util':path.chmod(0o700)
        (self.stage/'stage.cksum').write_bytes(manage.checksums(files))
    def install(self):
        self.staged();r=self.run_script('remote_install.sh',self.stage)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        return r
    def boot_ready(self):
        self.install()
        source=self.root/'firmware';source.write_bytes(b'original firmware')
        (self.p/'vehicle.cksum').write_bytes(manage.checksums({str(source):source.read_bytes()}))
        (self.p/'package.cksum').write_bytes(manage.checksums({str(self.p/n):(self.p/n).read_bytes() for n in ('ram_patch','boot.sh','plan.txt','vehicle.cksum')}))
    def calls(self):return (self.root/'calls').read_text().splitlines() if (self.root/'calls').exists() else []
    def test_install_enables_only_complete_package(self):
        self.install()
        self.assertTrue((self.p/'enabled').is_file());self.assertTrue((self.d/'NbtBtAudioPatch.manifest').is_file())
        for name in manage.PLUGIN_FILES:self.assertEqual((self.d/name).read_bytes(),(self.stage/'plugin'/name).read_bytes())
    def test_qnx_padded_stdin_checksums_install_and_boot(self):
        wrapper='qnx_cksum() { actual=$(cksum) || return 1; set -- $actual; printf " %s     %s STDIN\\n" "$1" "$2"; }\n'
        for name in ('remote_install.sh','boot.sh'):
            path=self.scripts[name]
            path.write_text(wrapper+path.read_text().replace('actual=$(cksum <','actual=$(qnx_cksum <'))
        self.boot_ready()
        r=self.run_script('boot.sh');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('--apply-enabled',self.calls())
    def test_existing_foreign_package_not_overwritten(self):
        self.staged();self.p.mkdir();(self.p/'foreign').write_text('keep')
        r=self.run_script('remote_install.sh',self.stage)
        self.assertNotEqual(r.returncode,0);self.assertEqual((self.p/'foreign').read_text(),'keep')
    def test_readable_special_firmware_file_checks_exact_content(self):
        # /dev/null stands in for QNX's readable, non-regular named file.
        self.boot_ready()
        (self.p/'vehicle.cksum').write_bytes(manage.checksums({'/dev/null':b''}))
        (self.p/'package.cksum').write_bytes(manage.checksums({str(self.p/n):(self.p/n).read_bytes() for n in ('ram_patch','boot.sh','plan.txt','vehicle.cksum')}))
        self.assertEqual(self.run_script('boot.sh').returncode,0)
        self.assertIn('--apply-enabled',self.calls())
    def test_special_firmware_wrong_checksum_refused(self):
        self.boot_ready()
        (self.p/'vehicle.cksum').write_bytes(manage.checksums({'/dev/null':b'wrong'}))
        (self.p/'package.cksum').write_bytes(manage.checksums({str(self.p/n):(self.p/n).read_bytes() for n in ('ram_patch','boot.sh','plan.txt','vehicle.cksum')}))
        self.assertNotEqual(self.run_script('boot.sh').returncode,0)
        self.assertEqual(self.calls(),[])
    def test_corrupt_upload_not_published(self):
        self.staged();(self.stage/'runtime/ram_patch').write_text('corrupt')
        self.assertNotEqual(self.run_script('remote_install.sh',self.stage).returncode,0)
        self.assertFalse(self.p.exists());self.assertFalse(self.d.exists())
    def test_failure_between_publications_never_enables(self):
        self.staged();p=self.scripts['remote_install.sh'];p.write_text(p.read_text().replace('mv "$B" "$D"','false # injected fault'))
        self.assertNotEqual(self.run_script('remote_install.sh',self.stage).returncode,0)
        self.assertTrue(self.p.exists());self.assertFalse((self.p/'enabled').exists());self.assertFalse(self.d.exists())
    def test_boot_checks_before_apply_once_per_boot(self):
        self.boot_ready()
        self.assertEqual(self.run_script('boot.sh').returncode,0)
        self.assertEqual(self.calls(),['--check','--selftest','--apply-enabled'])
        self.assertEqual(self.run_script('boot.sh').returncode,0)
        self.assertEqual(self.calls(),['--check','--selftest','--apply-enabled'])
    def test_disabled_boot_never_runs_helper(self):
        self.boot_ready();(self.p/'enabled').unlink()
        self.assertEqual(self.run_script('boot.sh').returncode,0);self.assertEqual(self.calls(),[])
    def test_firmware_change_refused(self):
        self.boot_ready();(self.root/'firmware').write_bytes(b'updated firmware')
        self.assertNotEqual(self.run_script('boot.sh').returncode,0);self.assertEqual(self.calls(),[])
    def test_helper_corruption_refused(self):
        self.boot_ready();(self.p/'ram_patch').write_text('changed')
        self.assertNotEqual(self.run_script('boot.sh').returncode,0);self.assertEqual(self.calls(),[])
    def test_late_bluetooth_selection_still_applies(self):
        self.boot_ready();(self.root/'fail-check').touch()
        import time
        with (self.root/'background.log').open('wb') as log:
            process=subprocess.Popen(['/bin/sh',str(self.scripts['boot.sh'])],stdout=log,stderr=log)
            try:
                deadline=time.monotonic()+5
                while self.calls().count('--check')<65 and time.monotonic()<deadline:time.sleep(.01)
                self.assertGreaterEqual(self.calls().count('--check'),65)
                self.assertIsNone(process.poll())
                self.assertNotIn('--apply-enabled',self.calls())
                (self.root/'fail-check').unlink()
                self.assertEqual(process.wait(timeout=3),0)
                self.assertEqual(self.calls()[-2:],['--selftest','--apply-enabled'])
            finally:
                if process.poll() is None:process.terminate();process.wait(timeout=3)
    def test_selftest_failure_not_patched(self):
        self.boot_ready();(self.root/'fail-selftest').touch()
        self.assertNotEqual(self.run_script('boot.sh').returncode,0);self.assertEqual(self.calls(),['--check','--selftest'])
    def test_disable_withdraws_autostart_and_verifies(self):
        self.install();r=self.run_script('remote_disable.sh',self.helper)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertFalse((self.p/'enabled').exists());self.assertFalse((self.d/'NbtBtAudioPatch.manifest').exists())
        self.assertTrue((self.d/'NbtBtAudioPatch.manifest.disabled').exists());self.assertEqual(self.calls(),['--stop','--check'])
        self.assertEqual(self.run_script('remote_disable.sh',self.helper).returncode,0)
    def test_disable_does_not_claim_failed_rollback_success(self):
        self.install();(self.root/'fail-check').touch();r=self.run_script('remote_disable.sh',self.helper)
        self.assertNotEqual(r.returncode,0);self.assertFalse((self.p/'enabled').exists())
        self.assertNotIn('DISABLED_AND_ORIGINAL_MEMORY_VERIFIED',r.stdout)
    def test_foreign_manifest_preserved_but_active_patch_stopped(self):
        self.install();(self.d/'NbtBtAudioPatch.manifest').write_text('foreign')
        r=self.run_script('remote_disable.sh',self.helper)
        self.assertNotEqual(r.returncode,0);self.assertEqual((self.d/'NbtBtAudioPatch.manifest').read_text(),'foreign')
        self.assertEqual(self.calls(),['--stop','--check']);self.assertFalse((self.p/'enabled').exists())
    def test_disable_while_waiting_prevents_apply(self):
        self.boot_ready();(self.root/'fail-check').touch()
        with (self.root/'background.log').open('wb') as log:
            process=subprocess.Popen(['/bin/sh',str(self.scripts['boot.sh'])],stdout=log,stderr=log)
            import time
            deadline=time.monotonic()+3
            while '--check' not in self.calls() and time.monotonic()<deadline:time.sleep(.01)
            r=self.run_script('remote_disable.sh',self.helper)
            process.wait(timeout=3)
        self.assertNotIn('--apply-enabled',self.calls());self.assertFalse((self.p/'enabled').exists())
        # Fake --check intentionally fails, so disable must report incomplete verification.
        self.assertNotEqual(r.returncode,0)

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
        with self.assertRaisesRegex(ValueError,'наблюдений'):manage.tested_session(self.p)
    def test_audio_only_plan_rejected(self):
        p=self.p/'plan.json';p.write_text(json.dumps(json.loads(p.read_text())[1:]))
        with self.assertRaisesRegex(ValueError,'both'):manage.tested_session(self.p)

if __name__=='__main__':unittest.main(verbosity=2)
