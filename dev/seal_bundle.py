#!/usr/bin/env python3
"""Maintainer step after reviewing/building/testing; NOT a compatibility bypass."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"

def main():
    # Explicit file allowlist prevents local vehicle files from entering the manifest.
    names = '''ram_patch.c ram_patch.experimental audio_payload.h status_trace.c
status_trace.experimental run.py prepare.py validate.py
host.py enet.py private_access.py patch_state.py ssh_transport.py nbt.py bootstrap.py requirements.txt verify_bundle.py setup.sh
resources/nbt-access.bin resources/nbt-ssh-password.bin
ssh_setup.py commands/run.command commands/rollback.command commands/install-autostart.command
commands/disable-autostart.command commands/status-autostart.command commands/pair.command
autostart/boot.sh autostart/boot_plugin.cpp autostart/libNbtBtAudioPatch.so
autostart/loader_check.c autostart/loader_check autostart/fs_util.c autostart/fs_util
autostart/NbtBtAudioPatch.manifest autostart/NbtBtAudioPatch.xml
autostart/NbtBtAudioPatch_ALL_Images.zip autostart/NbtBtAudioPatch_ALL_Texts.zip
autostart/features.py autostart/restart.py autostart/route_iphone.c autostart/route.h autostart/multiple.h autostart/route_iphone
autostart/manage.py autostart/update.py autostart/remote_install.sh autostart/remote_disable.sh
autostart/remote_update.sh autostart/paths.h autostart/supervisor.c autostart/supervisor
commands/update-autostart.command'''.split()
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    payload = {n: digest(APP/n) for n in ('ram_patch.experimental', 'status_trace.experimental')}
    (APP/'payload-sha256.json').write_text(json.dumps(payload, indent=2)+'\n', encoding='utf-8', newline='\n')
    names.append('payload-sha256.json')
    names = ['app/' + name for name in names] + ['start.cmd', 'start.command']
    manifest = dict(schema=1, files={n: digest(ROOT/n) for n in sorted(names)},
                    compatibility='Audio signatures and live checks. Microphone requires a matching phone stack.',
                    vehicle_validation='See docs/VEHICLE_TEST_2026-12-06.md in the source repository. Installation checks are separate.')
    (APP/'autostart/manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8', newline='\n')
    print('Bundle sealed locally. This does not certify vehicle compatibility.')

if __name__ == '__main__':
    main()
