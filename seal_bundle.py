#!/usr/bin/env python3
"""Maintainer step after reviewing/building/testing; NOT a compatibility bypass."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

def main():
    # Explicit file allowlist prevents local vehicle files from entering the manifest.
    names = '''ram_patch.c ram_patch.experimental audio_payload.h status_trace.c
status_trace.experimental run.py prepare.py validate.py
host.py enet.py private_access.py patch_state.py ssh_transport.py nbt.py bootstrap.py requirements.txt start.cmd start.command
resources/nbt-access.bin resources/nbt-ssh-password.bin
ssh_setup.py run.command rollback.command install-autostart.command
disable-autostart.command status-autostart.command pair.command
autostart/boot.sh autostart/boot_plugin.cpp autostart/libNbtBtAudioPatch.so
autostart/loader_check.c autostart/loader_check autostart/fs_util.c autostart/fs_util
autostart/NbtBtAudioPatch.manifest autostart/NbtBtAudioPatch.xml
autostart/NbtBtAudioPatch_ALL_Images.zip autostart/NbtBtAudioPatch_ALL_Texts.zip
autostart/features.py autostart/route_iphone.c autostart/route.h autostart/multiple.h autostart/route_iphone
autostart/manage.py autostart/update.py autostart/remote_install.sh autostart/remote_disable.sh
autostart/remote_update.sh autostart/paths.h autostart/supervisor.c autostart/supervisor
update-autostart.command'''.split()
    digest = lambda n: hashlib.sha256((HERE/n).read_bytes()).hexdigest()
    payload = {n: digest(n) for n in ('ram_patch.experimental', 'status_trace.experimental')}
    (HERE/'payload-sha256.json').write_text(json.dumps(payload, indent=2)+'\n', encoding='utf-8', newline='\n')
    names.append('payload-sha256.json')
    manifest = dict(schema=1, files={n: digest(n) for n in sorted(names)},
                    compatibility='Audio signatures and live checks. Microphone requires a matching phone stack.',
                    vehicle_validation='See docs/VEHICLE_TEST_2026-12-06.md for the vehicle test. Installation checks are separate.')
    (HERE/'autostart/manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8', newline='\n')
    print('Bundle sealed locally. This does not certify vehicle compatibility.')

if __name__ == '__main__':
    main()
