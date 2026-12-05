"""SSH byte transport bound to the Mac's ENET interface; never authenticates."""
import os
import re
import select
import socket
import subprocess
import sys


def cable():
    if sys.platform!='darwin':return None
    ports=subprocess.run(['/usr/sbin/networksetup','-listallhardwareports'],capture_output=True,text=True,check=True).stdout
    labels={dev:label for label,dev in re.findall(r'^Hardware Port: (.+)\nDevice: (\S+)',ports,re.M)}
    config=subprocess.run(['/sbin/ifconfig','-a'],capture_output=True,text=True,check=True).stdout
    found=[]
    for block in re.split(r'\n(?=\S)',config):
        interface=block.partition(':')[0];label=labels.get(interface,'').lower()
        addr=re.search(r'^\s*inet (169\.254\.\d+\.\d+)\b',block,re.M)
        if addr and re.search(r'^\s*status: active\s*$',block,re.M) and ('ethernet' in label or 'lan' in label) and not ('wireless' in label or 'wlan' in label):
            found.append((interface,addr[1]))
    if len(found)>1:raise RuntimeError('Несколько ENET-интерфейсов; неоднозначный маршрут')
    return found[0] if found else None


def main():
    if len(sys.argv)!=3:raise SystemExit(2)
    interface,address=sys.argv[1:]
    if not re.fullmatch(r'en[0-9]+',interface) or not re.fullmatch(r'169\.254\.[0-9]+\.[0-9]+',address):raise SystemExit(2)
    with socket.socket() as sock:
        sock.setsockopt(socket.IPPROTO_IP,25,socket.if_nametoindex(interface))
        sock.bind((address,0));sock.settimeout(6);sock.connect(('169.254.199.99',22));sock.settimeout(None)
        inputs=[0,sock]
        while sock in inputs:
            readable,_,_=select.select(inputs,[],[])
            if 0 in readable:
                data=os.read(0,65536)
                if data:sock.sendall(data)
                else:inputs.remove(0);sock.shutdown(socket.SHUT_WR)
            if sock in readable:
                data=sock.recv(65536)
                if not data:break
                while data:data=data[os.write(1,data):]

if __name__=='__main__':
    try:main()
    except (OSError,ValueError) as e:sys.exit('ENET transport: '+str(e))
