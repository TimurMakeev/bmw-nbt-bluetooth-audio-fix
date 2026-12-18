#!/usr/bin/env python3
"""Verify shipped files and ELF metadata; never connects to a vehicle."""
import hashlib
import json
from pathlib import Path
from validate import elf

HERE = Path(__file__).resolve().parent

def main():
    manifest = json.loads((HERE/'autostart/manifest.json').read_text(encoding='utf-8'))
    for name, digest in manifest['files'].items():
        if hashlib.sha256((HERE.parent/name).read_bytes()).hexdigest() != digest:
            raise SystemExit('Bundle checksum mismatch: '+name)
    for name in ('ram_patch.experimental', 'status_trace.experimental',
                 'autostart/route_iphone', 'autostart/loader_check', 'autostart/fs_util', 'autostart/supervisor'):
        meta = elf(HERE/name)
        if meta['needed'] != ['libc.so.3'] or meta['interpreter'] != '/usr/lib/ldqnx.so.2':
            raise SystemExit('Unexpected ELF dependencies: '+name)
    meta = elf(HERE/'autostart/libNbtBtAudioPatch.so')
    if set(meta['needed']) != {'libAppFramework.A.so', 'libc.so.3'}:
        raise SystemExit('Unexpected HMI plugin dependencies')
    info = next(s for s in meta['symbols'] if s['name'] == 'pluginAppInfo')
    if not info['defined'] or info['size'] != 20:
        raise SystemExit('Unexpected HMI plugin descriptor')
    print('Bundle checksums and ELF32/i386 metadata: OK. No vehicle changes.')

if __name__ == '__main__':
    main()
