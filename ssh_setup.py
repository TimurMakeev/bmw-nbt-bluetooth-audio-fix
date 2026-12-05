#!/usr/bin/env python3
"""Enroll this vehicle's SSH host key interactively; no patch or install."""
import subprocess
import tempfile
from pathlib import Path
from run import Session, DATA, KNOWN

def main():
    DATA.mkdir(mode=0o700, exist_ok=True)
    print('Connect your own NBT by ENET and open its SSH service first.')
    print('Check the host fingerprint shown by SSH before accepting it.')
    print('Credentials are entered in SSH and are never saved by this script.')
    with tempfile.TemporaryDirectory(prefix='nbt-pair-', dir='/tmp') as tmp:
        session = Session(Path(tmp)/'s', DATA)
        try:
            session.connect(first_use=True)
            result = session.call('uname -s')
            if result.stdout.strip() != b'QNX':
                raise RuntimeError('The selected SSH server did not identify itself as QNX')
            print('QNX SSH connection verified. Host key file: '+str(KNOWN))
        finally:
            try: session.close()
            except (OSError, subprocess.SubprocessError): pass

if __name__ == '__main__':
    main()
