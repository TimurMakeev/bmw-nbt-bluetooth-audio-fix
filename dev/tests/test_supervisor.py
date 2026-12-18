"""Real host fcntl/exec/shell lifecycle, with explicitly fake media operations."""
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from autostart import manage
from autostart.update import manifest_entries

HERE=Path(__file__).resolve().parents[2] / 'app' / 'autostart'

@unittest.skipIf(os.name=='nt','QNX shell/record lock exercised on macOS and Linux')
class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        self.rw=self.root/'rw';self.ram=self.root/'ram';self.rw.mkdir();self.ram.mkdir()
        self.p=self.rw/'NbtBtAudioPatch';self.d=self.rw/'Plugins/NbtBtAudioPatch'
        self.r=self.ram/'nbt-bt-autostart';self.lock=self.ram/'nbt-ram-patch.lock'
        self.stage=self.ram/'nbt-ram-auto-install-test';self.stage.mkdir()
        self.scripts={};self.processes=[]
        for name in ('remote_install.sh','remote_update.sh','remote_disable.sh','boot.sh'):
            text=(HERE/name).read_text().replace('/var/opt/hmi/data/rw',str(self.rw)).replace('/fs/ram3',str(self.ram))
            text=text.replace('PATH=/bin:', 'PATH='+str(self.root/'bin')+':/bin:')
            text=text.replace('sleep 3','sleep 0.03').replace('sleep 10','sleep 0.02').replace('sleep 1','sleep 0.01')
            script=self.root/name;script.write_text(text);self.scripts[name]=script
        self.supervisor=self.root/'supervisor'
        subprocess.run(['cc','-Wall','-Wextra','-Werror','-O1',
                        '-DNBT_PACKAGE="'+str(self.p)+'"','-DNBT_RAM="'+str(self.r)+'"',
                        '-DNBT_SUPERVISOR_LOCK="'+str(self.ram/'nbt-bt-supervisor.lock')+'"',
                        str(HERE/'supervisor.c'),'-o',str(self.supervisor)],check=True,capture_output=True)
        self.disable=self.ram/'nbt-ram-auto-disable-test';self.disable.mkdir()
        self.helper=self.disable/'ram_patch'
        self.helper.write_text('''#!/bin/sh
T='''+str(self.root)+'''
P='''+str(self.p)+'''
LOCK='''+str(self.lock)+'''
echo "$1" >> "$T/calls"
event() { eval "printf '%s' '$1' >&$EF"; }
restored_event() {
 if test -f "$T/missing-event"; then return; fi
 if test -f "$T/bad-event"; then event X; else event R; fi
 while test -f "$T/hold-eof"; do sleep 0.01; done
}
case "$1" in
--identity) test ! -f "$T/fail-check" || exit 2; cat "$T/generation";;
--check)
 if test -f "$T/unloaded"; then
  echo 'libNmeAvrcp.so: expected one live mapping, found 0' >&2
  echo PREFLIGHT_FAILED_NO_CHANGES >&2
  exit 2
 fi
 test ! -f "$T/fail-check";;
--selftest) test ! -f "$T/fail-selftest";;
--stop) touch "$T/stop";;
--apply-enabled-event)
 EF=$4
 cmp -s "$T/generation" "$3" || exit 2
 test -f "$P/enabled" || exit 2
 if test -f "$T/fail-apply"; then echo ROLLBACK_CONFIRMED_BY_GUARD; exit 3; fi
 mkdir "$LOCK" || exit 2
 cp "$3" "$T/active-generation"
 event A
 echo PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK
 touch "$LOCK/ready"
 if test -f "$T/oneshot"; then rm -f "$P/enabled"; fi
 while test -f "$P/enabled" && test ! -f "$T/stop" && cmp -s "$T/generation" "$T/active-generation"; do sleep 0.01; done
 rm -f "$T/stop"
 if test -f "$T/fail-restore"; then exit 3; fi
 if test -f "$T/guard-restore"; then
  rm "$T/guard-restore"
  (
   touch "$T/guard-pending"
   # QNX can retain the writer as the guard's parent until waitpid.
   # The background subshell inherits the writer shell's $$.
   if test -f "$T/wait-for-reap"; then
    while kill -0 "$$" 2>/dev/null && test -f "$P/enabled"; do sleep 0.01; done
    touch "$T/writer-reaped"
   fi
   while test -f "$T/hold-guard"; do sleep 0.01; done
   rm "$LOCK/ready"
   rmdir "$LOCK"
   echo ROLLBACK_CONFIRMED_BY_GUARD
   restored_event
   rm "$T/guard-pending"
  ) &
  exit 137
 fi
 rm "$LOCK/ready"
 rmdir "$LOCK"
 echo ROLLBACK_CONFIRMED_BY_GUARD
 restored_event
 echo ALL_ORIGINAL_BYTES_RESTORED;;
*) exit 2;;
esac
''');self.helper.chmod(0o700)
        self.fsutil=self.disable/'fs_util';self.fsutil.write_text('#!/bin/sh\ncase "$1" in sync) true;; rmdir) rmdir "$2";; *) exit 2;; esac\n');self.fsutil.chmod(0o700)
        shutil.copy2(self.supervisor,self.disable/'supervisor')
        (self.root/'generation').write_text('NBTMediaMainApp 100 1234 82ad14e\nlibNmeAvrcp.so 200 5678 b9039939\n')
        bindir=self.root/'bin';bindir.mkdir();pidin=bindir/'pidin'
        pidin.write_text('#!/bin/sh\ncat "'+str(self.root/'fake-processes')+'"\n');pidin.chmod(0o700)
        (self.root/'fake-processes').write_text('')
        self.env=dict(os.environ,PATH=str(bindir)+os.pathsep+os.environ.get('PATH',''))
    def tearDown(self):
        if self.p.exists():(self.p/'enabled').unlink(missing_ok=True)
        (self.root/'stop').touch()
        (self.root/'hold-eof').unlink(missing_ok=True)
        (self.root/'hold-guard').unlink(missing_ok=True)
        for p in self.processes:
            try:p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid,signal.SIGKILL);p.wait(timeout=2)
        self.tmp.cleanup()
    def run_script(self,name,*args):
        return subprocess.run(['/bin/sh',str(self.scripts[name]),*map(str,args)],capture_output=True,text=True,timeout=8,env=self.env)
    def staged(self,stage=None,mode=None,*,legacy_menu=None):
        stage=stage or self.stage
        firmware=self.root/'firmware';firmware.write_bytes(b'original firmware')
        runtime={n:b'x' for n in ('plan.txt','plan.json','installation.json')}
        runtime.update({'owner.txt':manage.OWNER.encode(),'ram_patch':self.helper.read_bytes(),'boot.sh':self.scripts['boot.sh'].read_bytes(),
                        'fs_util':self.fsutil.read_bytes(),'supervisor':self.supervisor.read_bytes(),'autostart.version':b'2\n',
                        'vehicle.cksum':manage.checksums({str(firmware):firmware.read_bytes()}),'plugin.manifest.original':(HERE/'NbtBtAudioPatch.manifest').read_bytes()})
        if mode:
            runtime['features']=(mode+'\n').encode()
            if mode=='mic':
                runtime['plan.txt']=b'NBT_RAM_PATCH_V2\n'
            if 'mic' in mode:
                runtime['route.cksum']=runtime['vehicle.cksum']
                runtime['route_iphone']=f"""#!/bin/sh
echo started >> {self.root}/mic
while test -f {self.p}/enabled; do sleep 0.02; done
echo stopped >> {self.root}/mic
exit 20
""".encode()
        plugins={n:(HERE/n).read_bytes() for n in manage.PLUGIN_FILES}
        if legacy_menu:
            plugins['NbtBtAudioPatch.xml']=plugins['NbtBtAudioPatch.xml'].replace(
                b'applicationType="TerminalUI"', f'applicationType="{legacy_menu}"'.encode())
        runtime['package.cksum']=manage.checksums({**{str(self.p/n):v for n,v in runtime.items()},**{str(self.d/n):v for n,v in plugins.items()}})
        files={**{'runtime/'+n:v for n,v in runtime.items()},**{'plugin/'+n:v for n,v in plugins.items()}}
        for name,data in files.items():
            path=stage/name;path.parent.mkdir(exist_ok=True);path.write_bytes(data);path.chmod(0o700)
        (stage/'stage.cksum').write_bytes(manage.checksums(files))
    def ready(self):
        self.staged();result=self.run_script('remote_install.sh',self.stage)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
    def begin(self):
        p=subprocess.Popen([str(self.p/'supervisor'),'--run'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        self.processes.append(p);return p
    def calls(self):return (self.root/'calls').read_text().splitlines() if (self.root/'calls').exists() else []
    def wait(self,predicate):
        deadline=time.monotonic()+4
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.01)
        self.fail('condition timeout; calls='+repr(self.calls())+' log='+((self.r/'boot.log').read_text() if (self.r/'boot.log').exists() else 'absent'))
    def active(self,count=1):return self.calls().count('--apply-enabled-event')>=count and (self.lock/'ready').is_file()
    def start_mode(self,mode):
        self.staged(mode=mode)
        result=self.run_script('remote_install.sh',self.stage)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        return self.begin()

    def change_mode(self,mode):
        stage=self.ram/('nbt-ram-auto-update-'+mode.replace('+','-'))
        stage.mkdir()
        self.staged(stage,mode)
        (stage/'previous.cksum').write_bytes((self.p/'package.cksum').read_bytes())
        result=self.run_script('remote_update.sh',stage)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((self.p/'features').read_text().strip(),mode)
        return self.begin()

    def mic_started(self,n=1):
        p=self.root/'mic'
        return p.exists() and p.read_text().count('started')>=n

    def test_multimedia_upgrade_keeps_both_services_and_manifest(self):
        self.check_menu_upgrade('Multimedia')

    def test_settings_upgrade_keeps_both_services_and_manifest(self):
        self.check_menu_upgrade('CarSharing')

    def check_menu_upgrade(self, previous):
        # Exercise real package metadata and update scripts with simulated services.
        self.staged(mode='audio+mic',legacy_menu=previous)
        result=self.run_script('remote_install.sh',self.stage)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        xml=self.d/'NbtBtAudioPatch.xml'
        manifest=self.d/'NbtBtAudioPatch.manifest'
        old_manifest=manifest.read_bytes()
        self.assertEqual(ET.parse(xml).find('pluginApp').get('applicationType'),previous)
        self.begin()
        self.wait(lambda:self.active() and self.mic_started())
        self.change_mode('audio+mic')
        self.wait(lambda:self.active(2) and self.mic_started(2))
        self.assertEqual(manifest.read_bytes(),old_manifest)
        self.assertEqual(ET.parse(manifest).findtext('config/autoStart'),'yes')
        self.assertEqual(ET.parse(manifest).findtext('config/parameters/DescFile'),'{pluginDir}/'+xml.name)
        apps=ET.parse(xml).findall('pluginApp')
        self.assertEqual([app.get('applicationType') for app in apps],['TerminalUI'])
        self.assertIsNone(apps[0].find('.//entryButton'))
        self.assertIsNone(apps[0].find('.//focusEvent'))
        self.assertIsNotNone(apps[0].find('hmiStates/hmiState'))
        self.assertTrue((self.p/'enabled').is_file())
        self.assertFalse((self.p/'route.disabled').exists())

        # The simulated microphone can outlive the supervisor. Wait for its
        # final log write before TemporaryDirectory removes the test files.
        (self.p/'enabled').unlink()
        self.wait(lambda:(self.root/'mic').read_text().splitlines()==['started','stopped']*2)

    def test_mic_first_add_audio_and_remove_mic(self):
        (self.root/'fail-check').touch()
        self.start_mode('mic')
        self.wait(self.mic_started)
        self.assertEqual(self.calls(),[])
        (self.root/'fail-check').unlink()
        self.change_mode('audio+mic')
        self.wait(lambda:self.active() and self.mic_started(2))
        self.change_mode('audio')
        self.wait(lambda:self.active(2))
        self.assertFalse((self.p/'route_iphone').exists())
        self.assertEqual((self.root/'mic').read_text().splitlines(),['started','stopped']*2)

    def test_audio_first_no_playback_add_mic_and_remove_audio(self):
        (self.root/'fail-check').touch()
        (self.root/'unloaded').touch()
        self.start_mode('audio')
        self.wait(lambda:'--identity' in self.calls())
        self.change_mode('audio+mic')
        self.wait(self.mic_started)
        self.assertNotIn('--apply-enabled-event',self.calls())
        self.change_mode('mic')
        self.wait(lambda:self.mic_started(2))
        self.assertNotIn('--apply-enabled-event',self.calls())
        result=self.run_script('remote_disable.sh',self.helper)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('DISABLED_NO_AUDIO_SESSION',result.stdout)

    def test_no_music_rollback_without_prior_apply(self):
        (self.root/'fail-check').touch()
        (self.root/'unloaded').touch()
        self.start_mode('audio')
        self.wait(lambda:'--identity' in self.calls())
        result=self.run_script('remote_disable.sh',self.helper)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('DISABLED_NO_AUDIO_SESSION',result.stdout)

    def test_missing_mapping_never_hides_unconfirmed_restore(self):
        (self.root/'fail-check').touch()
        (self.root/'unloaded').touch()
        self.start_mode('audio')
        self.wait(lambda:'--identity' in self.calls())
        (self.r/'patch.log').write_text('PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK\n')
        result=self.run_script('remote_disable.sh',self.helper)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('ROLLBACK_UNCONFIRMED',result.stdout)

    def test_native_lock_survives_exec_and_releases_on_exit(self):
        r=subprocess.run([str(self.supervisor),'--selftest'],capture_output=True,text=True,timeout=8)
        self.assertEqual(r.returncode,0,r.stderr);self.assertIn('SELFTEST_OK',r.stdout)
    def test_install_checks_complete_package(self):
        self.ready();self.assertTrue((self.p/'enabled').is_file());self.assertEqual((self.p/'supervisor').read_bytes(),self.supervisor.read_bytes())
    def test_qnx_padded_stdin_checksums_install_boot_and_update(self):
        wrapper='qnx_cksum() { actual=$(cksum) || return 1; set -- $actual; printf " %s     %s STDIN\\n" "$1" "$2"; }\n'
        for name in ('remote_install.sh','boot.sh','remote_update.sh'):
            path=self.scripts[name]
            path.write_text(wrapper+path.read_text().replace('actual=$(cksum <','actual=$(qnx_cksum <'))
        self.ready();self.begin();self.wait(lambda:self.active());stage=self.update_stage()
        r=self.run_script('remote_update.sh',stage)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def special_firmware(self,data):
        self.ready()
        (self.p/'vehicle.cksum').write_bytes(manage.checksums({'/dev/null':data}))
        (self.p/'package.cksum').write_bytes(manage.checksums({str(self.p/n):(self.p/n).read_bytes() for n in ('ram_patch','boot.sh','plan.txt','vehicle.cksum')}))
    def test_readable_special_firmware_file_checks_exact_content(self):
        # QNX zipped resources need readable-content checks, not regular-file size.
        self.special_firmware(b'');self.begin();self.wait(lambda:self.active())
    def test_special_firmware_wrong_checksum_refused(self):
        self.special_firmware(b'wrong');p=self.begin()
        self.assertNotEqual(p.wait(timeout=3),0);self.assertEqual(self.calls(),[])
    def test_existing_package_refused(self):
        self.staged();self.p.mkdir();(self.p/'foreign').write_text('keep')
        self.assertNotEqual(self.run_script('remote_install.sh',self.stage).returncode,0)
        self.assertEqual((self.p/'foreign').read_text(),'keep')
    def test_corrupt_upload_not_published(self):
        self.staged();(self.stage/'runtime/ram_patch').write_text('corrupt')
        self.assertNotEqual(self.run_script('remote_install.sh',self.stage).returncode,0);self.assertFalse(self.p.exists())
    def test_failed_install_between_publications_never_enables(self):
        self.staged();s=self.scripts['remote_install.sh'];s.write_text(s.read_text().replace('mv "$B" "$D"','false'))
        self.assertNotEqual(self.run_script('remote_install.sh',self.stage).returncode,0);self.assertFalse((self.p/'enabled').exists())
    def test_disabled_no_helper(self):
        self.ready();(self.p/'enabled').unlink();p=self.begin();self.assertEqual(p.wait(timeout=3),0);self.assertEqual(self.calls(),[])
    def test_firmware_and_payload_corruption_refused(self):
        self.ready();(self.root/'firmware').write_bytes(b'changed');p=self.begin();self.assertNotEqual(p.wait(timeout=3),0);self.assertEqual(self.calls(),[])
    def test_helper_corruption_refused(self):
        self.ready();(self.p/'ram_patch').write_text('changed');p=self.begin();self.assertNotEqual(p.wait(timeout=3),0);self.assertEqual(self.calls(),[])
    def test_old_attempted_and_stale_directory_do_not_block_v2(self):
        self.ready();self.r.mkdir();(self.r/'attempted').touch();(self.ram/'nbt-bt-autostart.lock').mkdir()
        self.begin();self.wait(lambda:self.active())
    def test_late_bluetooth_and_stable_generation(self):
        self.ready();(self.root/'fail-check').touch();self.begin()
        self.wait(lambda:self.calls().count('--identity')>=7);self.assertNotIn('--apply-enabled-event',self.calls())
        (self.root/'fail-check').unlink();self.wait(lambda:self.active())
        self.assertGreaterEqual(self.calls().count('--identity'),12)
    def test_selftest_failure_never_applies(self):
        self.ready();(self.root/'fail-selftest').touch();p=self.begin();self.assertNotEqual(p.wait(timeout=3),0)
        self.assertNotIn('--apply-enabled-event',self.calls())
        self.begin();time.sleep(.12)
        self.assertEqual(self.calls().count('--selftest'),1)
    def test_new_start_time_reapplies_without_hmi_restart(self):
        self.ready();p=self.begin();self.wait(lambda:self.active())
        (self.root/'generation').write_text('NBTMediaMainApp 100 1235 82ad14e\nlibNmeAvrcp.so 200 5678 b9039939\n')
        self.wait(lambda:self.active(2));self.assertIsNone(p.poll())
    def test_clean_stop_reapplies_same_generation(self):
        self.ready();self.begin();self.wait(lambda:self.active());(self.root/'stop').touch();self.wait(lambda:self.active(2))
    def guardian_failure(self,hold=False):
        self.ready();(self.root/'guard-restore').touch()
        if hold:(self.root/'hold-guard').touch()
        self.begin();self.wait(lambda:self.active());(self.root/'stop').touch()
    def test_sleep_reaps_writer_before_guardian_closes_pipe(self):
        (self.root/'wait-for-reap').touch()
        self.guardian_failure(hold=True)
        self.wait(lambda:(self.root/'writer-reaped').exists())
        self.assertTrue(self.lock.exists())
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
        (self.root/'fail-check').touch()
        (self.root/'hold-guard').unlink()
        self.wait(lambda:not self.lock.exists())
        self.wait(lambda:'WAITING_FOR_MEDIA' in (self.r/'boot.log').read_text().splitlines())
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
        (self.root/'fail-check').unlink()
        self.wait(lambda:self.active(2))
        self.assertIn('SESSION_RESTORED_EVENT',(self.r/'patch.previous.log').read_text())
        self.assertEqual(self.calls().count('--selftest'),2)
    def test_delayed_guardian_restore_retries_same_generation(self):
        self.guardian_failure(hold=True)
        self.wait(lambda:(self.root/'guard-pending').exists())
        time.sleep(.15);self.assertEqual(self.calls().count('--apply-enabled-event'),1)
        (self.root/'hold-guard').unlink();self.wait(lambda:self.active(2))
        log=(self.r/'boot.log').read_text()
        self.assertIn('PATCH_SESSION_EXIT result=0',log)
        self.assertIn('SESSION_RESTORED_EVENT',(self.r/'patch.previous.log').read_text())
        self.assertNotIn('COOLDOWN',log)
        self.assertEqual(self.calls().count('--selftest'),2)
    def test_guardian_confirmation_does_not_override_bad_original_bytes(self):
        self.guardian_failure(hold=True);self.wait(lambda:(self.root/'guard-pending').exists())
        (self.root/'fail-check').touch();(self.root/'hold-guard').unlink()
        self.wait(lambda:not self.lock.exists());time.sleep(.15)
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
        (self.root/'fail-check').unlink();self.wait(lambda:self.active(2))
    def test_live_old_helper_blocks_guardian_recovery(self):
        (self.root/'fake-processes').write_text('123 '+str(self.p/'ram_patch')+' --apply-enabled-event\n')
        self.guardian_failure();self.wait(lambda:not self.lock.exists())
        time.sleep(.2);self.assertEqual(self.calls().count('--apply-enabled-event'),1)
        (self.root/'fake-processes').write_text('');self.wait(lambda:self.active(2))
    def test_mismatched_recovery_identity_refused(self):
        self.guardian_failure(hold=True);self.wait(lambda:(self.root/'guard-pending').exists())
        (self.r/'recovery.identity').write_text('another launch\n')
        (self.root/'hold-guard').unlink();self.wait(lambda:not self.lock.exists())
        time.sleep(.2);self.assertEqual(self.calls().count('--apply-enabled-event'),1)
    def test_disable_before_guardian_event_never_reapplies(self):
        self.guardian_failure(hold=True)
        self.wait(lambda:(self.root/'guard-pending').exists())
        (self.p/'enabled').unlink();(self.root/'hold-guard').unlink();time.sleep(.2)
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
    def test_event_requires_eof_from_guardian(self):
        (self.root/'hold-eof').touch();self.guardian_failure()
        self.wait(lambda:not self.lock.exists())
        time.sleep(.15);self.assertEqual(self.calls().count('--apply-enabled-event'),1)
        self.assertNotIn('SESSION_RESTORED_EVENT',(self.r/'patch.log').read_text())
        (self.root/'hold-eof').unlink();self.wait(lambda:self.active(2))
    def test_missing_event_refused_even_with_guardian_log(self):
        (self.root/'missing-event').touch();self.guardian_failure()
        self.wait(lambda:not self.lock.exists());time.sleep(.2)
        self.assertIn('SESSION_EVENT_UNCONFIRMED',(self.r/'patch.log').read_text())
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
    def test_malformed_event_refused(self):
        (self.root/'bad-event').touch();self.guardian_failure()
        self.wait(lambda:not self.lock.exists());time.sleep(.2)
        self.assertIn('SESSION_EVENT_UNCONFIRMED',(self.r/'patch.log').read_text())
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
    def test_stale_guard_log_cannot_recover_failed_selftest(self):
        self.ready();self.r.mkdir()
        (self.r/'patch.log').write_text('PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK\nROLLBACK_CONFIRMED_BY_GUARD\n')
        (self.r/'recovery.identity').write_bytes((self.root/'generation').read_bytes())
        (self.root/'fail-selftest').touch();p=self.begin();self.assertNotEqual(p.wait(timeout=3),0)
        self.assertFalse((self.r/'recovery.identity').exists())
        self.begin();time.sleep(.15)
        self.assertEqual(self.calls().count('--selftest'),1)
        self.assertNotIn('--apply-enabled-event',self.calls())
    def test_failed_apply_not_retried_same_generation(self):
        self.ready();(self.root/'fail-apply').touch();self.begin()
        self.wait(lambda:self.calls().count('--apply-enabled-event')==1);time.sleep(.15)
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
        (self.root/'fail-apply').unlink();(self.root/'generation').write_text('NBTMediaMainApp 101 1235 82ad14e\nlibNmeAvrcp.so 200 5678 b9039939\n')
        self.wait(lambda:self.active(2))
    def test_unfinished_restore_blocks_even_new_generation(self):
        self.ready();self.begin();self.wait(lambda:self.active());(self.root/'fail-restore').touch()
        (self.root/'generation').write_text('new-generation\n');self.wait(lambda:(self.r/'state').read_text().strip()=='WAITING_FOR_PATCH_OR_RESTORE')
        time.sleep(.1);self.assertEqual(self.calls().count('--apply-enabled-event'),1);self.assertTrue(self.lock.exists())
    def test_two_supervisors_only_one_writer(self):
        self.ready();self.begin();self.wait(lambda:self.active());second=self.begin();self.assertEqual(second.wait(timeout=2),0)
        self.assertEqual(self.calls().count('--apply-enabled-event'),1)
    def test_killed_waiting_supervisor_releases_record_lock(self):
        self.ready();(self.root/'fail-check').touch();first=self.begin();self.wait(lambda:len(self.calls())>=2)
        os.killpg(first.pid,signal.SIGKILL);first.wait(timeout=2)
        (self.root/'fail-check').unlink();self.begin();self.wait(lambda:self.active())
    def test_disable_active_restores_and_stops_supervisor(self):
        self.ready();p=self.begin();self.wait(lambda:self.active())
        r=self.run_script('remote_disable.sh',self.helper);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(p.wait(timeout=2),0);self.assertFalse(self.lock.exists());self.assertFalse((self.p/'enabled').exists())
        self.assertIn('DISABLED_AND_ORIGINAL_MEMORY_VERIFIED',r.stdout)
    def test_disable_while_waiting_does_not_apply(self):
        self.ready();(self.root/'fail-check').touch();p=self.begin();self.wait(lambda:len(self.calls())>=2)
        r=self.run_script('remote_disable.sh',self.helper);self.assertNotEqual(r.returncode,0);p.wait(timeout=2)
        self.assertNotIn('--apply-enabled-event',self.calls())
    def test_unconfirmed_rollback_never_reported_success(self):
        self.ready();self.begin();self.wait(lambda:self.active());(self.root/'fail-restore').touch()
        r=self.run_script('remote_disable.sh',self.helper);self.assertNotEqual(r.returncode,0)
        self.assertNotIn('DISABLED_AND_ORIGINAL_MEMORY_VERIFIED',r.stdout);self.assertTrue(self.lock.exists())
    def test_foreign_manifest_preserved_on_disable(self):
        self.ready();(self.d/'NbtBtAudioPatch.manifest').write_text('foreign')
        r=self.run_script('remote_disable.sh',self.helper);self.assertNotEqual(r.returncode,0)
        self.assertEqual((self.d/'NbtBtAudioPatch.manifest').read_text(),'foreign');self.assertFalse((self.p/'enabled').exists())
    def update_stage(self):
        stage=self.ram/'nbt-ram-auto-update-test';stage.mkdir();self.staged(stage)
        (stage/'previous.cksum').write_bytes((self.p/'package.cksum').read_bytes());return stage
    def test_update_preserves_backup_and_unlisted_old_files(self):
        self.ready();(self.p/'private-coding-backup').write_text('keep');stage=self.update_stage()
        r=self.run_script('remote_update.sh',stage);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        old=self.rw/('.NbtBtAudioPatch-backup-'+stage.name)
        self.assertEqual((old/'runtime/private-coding-backup').read_text(),'keep');self.assertFalse((old/'runtime/enabled').exists())
        self.assertTrue((self.p/'enabled').exists());self.assertIn('UPDATED_V2_VERIFIED',r.stdout)
    def test_update_active_package_waits_for_originals(self):
        self.ready();p=self.begin();self.wait(lambda:self.active());stage=self.update_stage()
        r=self.run_script('remote_update.sh',stage);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(p.wait(timeout=2),0);self.assertFalse(self.lock.exists())
        self.assertFalse((self.r/'patch.log').exists());self.assertFalse((self.r/'blocked.identity').exists())
        self.assertFalse((self.r/'recovery.identity').exists())
    def test_update_failure_after_first_publication_restores_disabled_old(self):
        self.ready();(self.p/'private-coding-backup').write_text('keep');stage=self.update_stage()
        s=self.scripts['remote_update.sh'];s.write_text(s.read_text().replace('mv "$B" "$D"','false'))
        r=self.run_script('remote_update.sh',stage);self.assertNotEqual(r.returncode,0)
        self.assertEqual((self.p/'private-coding-backup').read_text(),'keep');self.assertFalse((self.p/'enabled').exists())
        self.assertTrue((self.d/'NbtBtAudioPatch.manifest.disabled').exists())
    def test_update_stale_legacy_launcher_only_removed_after_memory_check(self):
        self.ready();legacy=self.ram/'nbt-bt-autostart.lock';legacy.mkdir();stage=self.update_stage()
        r=self.run_script('remote_update.sh',stage);self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertFalse(legacy.exists())
    def test_update_refuses_unfinished_restore_without_replacing_files(self):
        self.ready();stage=self.update_stage();self.lock.mkdir()
        r=self.run_script('remote_update.sh',stage);self.assertNotEqual(r.returncode,0)
        self.assertTrue(self.lock.exists());self.assertFalse((self.p/'enabled').exists());self.assertNotIn('UPDATED_V2_VERIFIED',r.stdout)
    def test_update_foreign_or_changed_package_refused_before_disable(self):
        self.ready();stage=self.update_stage();(stage/'previous.cksum').write_text('different')
        r=self.run_script('remote_update.sh',stage);self.assertNotEqual(r.returncode,0);self.assertTrue((self.p/'enabled').exists())

class ManifestTests(unittest.TestCase):
    def test_external_path_rejected(self):
        with self.assertRaises(ValueError):manifest_entries(b'0 0 /etc/passwd\n')
    def test_incomplete_rejected(self):
        with self.assertRaises(ValueError):manifest_entries(b'')
    def test_duplicate_rejected(self):
        line=('0 0 '+manage.P+'/owner.txt\n').encode()
        with self.assertRaises(ValueError):manifest_entries(line+line)

if __name__=='__main__':unittest.main(verbosity=2)
