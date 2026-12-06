"""Real loopback SSH integration tests with an ephemeral, fake QNX server.
Only 127.0.0.1 is contacted. No head unit commands or credentials are used.
"""
import os
import queue
import socket
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import paramiko
from host import Settings
from ssh_transport import Connection, fingerprint


class Server(paramiko.ServerInterface):
    def __init__(self, password):
        self.password = password
        self.commands = queue.Queue()
        self.auth_count = 0
        self.finish=threading.Event()

    def check_auth_password(self, username, password):
        self.auth_count += 1
        return paramiko.AUTH_SUCCESSFUL if username == 'root' and password == self.password else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username): return 'password'
    def check_channel_request(self, kind, chanid): return paramiko.OPEN_SUCCEEDED if kind == 'session' else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        if command==b'no-ack':
            self.finish.wait(3)
            return False
        self.commands.put((channel,command.decode('ascii')))
        return True


class LoopbackServer:
    def __init__(self, key, password, system=b'QNX\n'):
        self.listener=socket.socket();self.listener.bind(('127.0.0.1',0));self.listener.listen(1)
        self.listener.settimeout(3)
        self.port=self.listener.getsockname()[1]
        self.key=key;self.server=Server(password);self.system=system
        self.replies = {}
        self.done=threading.Event();self.transport=None;self.workers=[];self.channels=[]
        self.thread=threading.Thread(target=self.serve,daemon=True);self.thread.start()

    def serve(self):
        try:
            sock,_=self.listener.accept()
            self.transport=paramiko.Transport(sock)
            security=self.transport.get_security_options()
            # Exercise the legacy algorithms required by the original NBT.
            security.kex=('diffie-hellman-group1-sha1',)
            security.ciphers=('aes128-cbc',)
            security.key_types=('ssh-rsa',)
            self.transport.add_server_key(self.key)
            self.transport.start_server(server=self.server)
            while not self.done.is_set() and self.transport.is_active():
                accepted=self.transport.accept(timeout=.05)
                if accepted is not None:self.channels.append(accepted)
                try:channel,command=self.server.commands.get(timeout=.05)
                except queue.Empty:continue
                worker=threading.Thread(target=self.execute,args=(channel,command),daemon=True)
                self.workers.append(worker);worker.start()
        except (OSError, EOFError, paramiko.SSHException):
            pass

    def execute(self, channel, command):
        try:
            if command=='uname -s': channel.sendall(self.system)
            elif command in self.replies: channel.sendall(self.replies[command])
            elif command=='roundtrip':
                channel.sendall_stderr(b'E'*2300000)
                data=bytearray()
                while True:
                    chunk=channel.recv(65536)
                    if not chunk:break
                    data.extend(chunk)
                channel.sendall(bytes(data))
            elif command=='hang':
                channel.sendall(b'before-timeout');self.done.wait(3)
            elif command=='fail':
                channel.sendall_stderr(b'expected failure');channel.send_exit_status(7);return
            else: raise AssertionError(command)
            channel.send_exit_status(0)
        except (OSError, EOFError):
            pass
        finally:
            channel.close()

    def close(self):
        self.done.set();self.server.finish.set()
        if self.transport:self.transport.close()
        self.listener.close();self.thread.join(4)
        for worker in self.workers:worker.join(4)


class SshIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key=paramiko.RSAKey.generate(2048)
        cls.other_key=paramiko.RSAKey.generate(2048)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='NBT SSH тест ')
        self.folder=Path(self.tmp.name)
        self.password=os.urandom(16).hex()
        self.server=LoopbackServer(self.key,self.password)
        self.settings=Settings(host='127.0.0.1',port=self.server.port)
        self.known=self.folder/'known_hosts'
        self.connection=Connection(self.folder,settings=self.settings,known=self.known)
        self.password_patch=patch('ssh_transport.getpass.getpass',return_value=self.password)
        self.prompt=self.password_patch.start()

    def tearDown(self):
        self.connection.close();self.server.close();self.password_patch.stop();self.tmp.cleanup()

    def pin(self,key=None):
        keys=paramiko.HostKeys();value=key or self.key
        keys.add(f'[127.0.0.1]:{self.server.port}',value.get_name(),value)
        keys.save(str(self.known))

    def test_pair_confirms_key_and_persists_only_after_qnx_check(self):
        with patch('builtins.input',return_value='yes'):
            self.connection.connect(first_use=True)
        self.assertTrue(self.known.exists())
        self.assertEqual(self.connection.identity['host_key'],fingerprint(self.key))
        for path in self.folder.iterdir():self.assertNotIn(self.password.encode(),path.read_bytes())

    def test_unknown_key_refused_before_password(self):
        with self.assertRaisesRegex(RuntimeError,'pair'):self.connection.connect()
        self.prompt.assert_not_called();self.assertFalse(self.known.exists())

    def test_changed_key_cannot_be_overwritten_even_by_pair(self):
        self.pin(self.other_key);before=self.known.read_bytes()
        with self.assertRaisesRegex(RuntimeError,'изменился'):self.connection.connect(first_use=True)
        self.prompt.assert_not_called();self.assertEqual(self.known.read_bytes(),before)

    def test_declined_key_does_not_authenticate(self):
        with patch('builtins.input',return_value='no'),self.assertRaises(RuntimeError):
            self.connection.connect(first_use=True)
        self.prompt.assert_not_called();self.assertFalse(self.known.exists())

    def test_binary_upload_download_and_large_stderr_do_not_deadlock(self):
        self.pin();self.connection.connect()
        data=bytes(range(256))*12000
        result=self.connection.call('roundtrip',data=data,timeout=20)
        self.assertEqual(result.stdout,data)
        self.assertEqual(result.stderr,b'E'*2300000)
        self.assertEqual(result.returncode,0)

    def test_command_exit_status_is_not_lost(self):
        self.pin();self.connection.connect()
        self.assertEqual(self.connection.call('fail',check=False).returncode,7)
        with self.assertRaisesRegex(RuntimeError,'код 7'):self.connection.call('fail')

    def test_timeout_preserves_partial_output(self):
        self.pin();self.connection.connect()
        with self.assertRaises(subprocess.TimeoutExpired) as caught:
            self.connection.call('hang',timeout=.2)
        self.assertEqual(caught.exception.output,b'before-timeout')

    def test_exec_request_without_ack_is_bounded(self):
        self.pin();self.connection.connect()
        with self.assertRaises(subprocess.TimeoutExpired):
            self.connection.call('no-ack',timeout=.2)

    def test_non_qnx_host_is_not_enrolled(self):
        self.server.system=b'Linux\n'
        with patch('builtins.input',return_value='yes'),self.assertRaisesRegex(RuntimeError,'QNX'):
            self.connection.connect(first_use=True)
        self.assertFalse(self.known.exists())


if __name__=='__main__':unittest.main(verbosity=2)
