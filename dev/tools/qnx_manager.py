"""BMW HMIControl client limited to the disposable viewer's local MTP port."""
import hashlib
import json
from pathlib import Path
import re
import socket
import time


LOAD, UNLOAD = 0xC32, 0xC33
# Guest sample number, function, expected response opcode and data after the handle.
STEPS = [(3, UNLOAD, 13, "00"), (6, UNLOAD, 9, "0400"), (9, LOAD, 13, "00"),
         (12, UNLOAD, 13, "00"), (15, LOAD, 13, "00")]


def verify_profile(hmi, package):
    # Function numbers and instance offsets were checked only for this pair.
    if hashlib.sha256(hmi).hexdigest() != "554b67d4d6317cfb1715d544874fae8ddd2c975be503c9e2514e2dc2f3a0d693":
        raise ValueError("Unverified HmiMain3D build")
    plugin = (package / "libNbtBtAudioPatch.so").read_bytes()
    if hashlib.sha256(plugin).hexdigest() != "252aec24d4c7767f4f59db87c0eee7069e31c73b8765da16d6e03f780a49cb57":
        raise ValueError("Recheck the observer offsets for this plugin")


def hmi_owner(packet):
    # Use the full registry. HMIControl in this firmware is CF/01.
    if len(packet) < 8 or packet[2:4] != b"\x07\x01" or packet[6:8] != b"\0\0":
        return None
    if len(packet) != 8 + 4 * int.from_bytes(packet[4:6], "big"):
        return None
    owners = {int.from_bytes(packet[i:i+2], "big") for i in range(8, len(packet), 4)
              if packet[i+2:i+4] == b"\xcf\x01"} - {0, 65535}
    return next(iter(owners)) if len(owners) == 1 else None


def monitor(info, stop, out):
    """Called by qnx_menu only for a newly started guest. No external address option."""
    from native_controls import MtpPacket, MtpStream, NativeCcsPeripheral, data_frame
    from PIL import Image
    folder = Path(info["run_directory"])
    serial = folder / "serial_com1.log"
    replies = []
    stream = MtpStream()
    device = None
    advertised = False
    sent = 0
    shots = [(19, "before", 13), (21, "down", 14), (23, "up", None)]
    deadline = time.monotonic() + 105
    try:
        while not stop.is_set() and time.monotonic() < deadline:
            try:
                conn = socket.create_connection(("127.0.0.1", info["input_port"]), timeout=.2)
                break
            except OSError:
                stop.wait(.1)
        else:
            return
        with conn:
            while not stop.is_set() and time.monotonic() < deadline:
                log = serial.read_text(errors="replace") if serial.exists() else ""
                if "HMI_PROBE_DONE " in log:
                    break
                if device and not advertised and (folder / "frame.ppm").exists():
                    conn.sendall(device.register_frames()[-1])
                    conn.sendall(bytes.fromhex("00 07 01 00 05 cf 01"))
                    stop.wait(.45)
                    for packet in device.power_status() + device.monitor_status():
                        conn.sendall(packet)
                    advertised = True
                if advertised and sent < len(STEPS) and f"BMW_STATE {STEPS[sent][0]} " in log:
                    handle = (0x4211 + sent).to_bytes(2, "big")
                    # String encoding 2, NUL terminator, RW plugin directory (1).
                    payload = handle + b"\x02NbtBtAudioPatch\0\x01"
                    conn.sendall(data_frame(device.target, 0xCF, 1, STEPS[sent][1], payload, operation=6))
                    sent += 1
                if shots and f"BMW_STATE {shots[0][0]} " in log:
                    _, name, key = shots.pop(0)
                    with Image.open(folder / "frame.ppm") as frame:
                        frame.save(out / (name + ".png"))
                    if key:
                        conn.sendall(bytes((0, 8, 0xfe, 1, key, 0, 0, 1)))
                try:
                    buf = conn.recv(65536)
                except TimeoutError:
                    continue
                if not buf:
                    break
                for packet in stream.feed(buf):
                    if device is None:
                        owner = hmi_owner(packet)
                        if owner:
                            device = NativeCcsPeripheral(owner, rotary_status_version=1)
                    if device:
                        for reply in device.on_native_packet(packet):
                            conn.sendall(reply)
                        msg = MtpPacket.parse(packet)
                        if ((msg.target, msg.fblock, msg.instance) == (device.target, 0xCF, 1)
                                and msg.function in (LOAD, UNLOAD)):
                            replies.append([msg.function, msg.operation, msg.payload.hex()])
                            print("HMIControl", hex(msg.function), hex(msg.operation), msg.payload.hex(), flush=True)
    finally:
        (out / "responses.json").write_text(json.dumps(replies), encoding="ascii")
        stop.set()


def validate_manager(out):
    from PIL import Image
    files = {row["path"]: row["sha256"] for row in json.loads((out / "manifest.json").read_text())["files"]}
    package = Path(__file__).resolve().parents[2] / "app/autostart"
    for name in ("libNbtBtAudioPatch.so", "NbtBtAudioPatch.manifest"):
        if files.get("probe/plugin/" + name) != hashlib.sha256((package / name).read_bytes()).hexdigest():
            raise ValueError("The guest does not contain the shipped " + name)
    if any("lifecycle" in name for name in files):
        raise ValueError("Unexpected lifecycle adapter in guest")
    log = (out / "serial_com1.log").read_text(errors="replace")
    replies = json.loads((out / "responses.json").read_text())
    expected = [[fid, op, f"{0x4211+i:04x}" + body] for i, (_, fid, op, body) in enumerate(STEPS)]
    if replies != expected:
        raise ValueError("Unexpected BMW results, handles or negative control")
    samples = re.findall(r"^BMW_STATE (\d+) instance=([01]) worker=1 pinned=1$", log, re.M)
    if [int(n) for n, _ in samples] != list(range(33)):
        raise ValueError("Incomplete samples or lost worker/pin")
    states = "".join(state for _, state in samples)
    if (not re.fullmatch("1+0+1+0+1+", states) or
            "".join(states[i] for i in (2, 5, 8, 11, 14, 17, 32)) != "1001011"):
        raise ValueError("Expected two unload/reload cycles and a rejected second unload")
    hmis = re.findall(r"^BMW_(HMI|READY|DONE) (\d+)$", log, re.M)
    if [marker for marker, _ in hmis] != ["HMI", "READY", "DONE"]:
        raise ValueError("Incomplete guest observation")
    hmis = [pid for _, pid in hmis]
    owners = re.findall(r"^SUPERVISOR_RUNNING pid=(\d+)$", log, re.M)
    if (len(set(hmis)) != 1 or len(owners) != 2 or len(set(owners)) != 1
            or re.findall(r"^\s*(\d+) /boot/bin/HmiMain3D\b", log, re.M) != hmis[:2]
            or re.findall(r"^\s*(\d+) .*?/NbtBtAudioPatch/boot\.sh --supervised\b", log, re.M) != owners
            or re.findall(r"^AUTOSTART_V2_ENTRY pid=(\d+)$", log, re.M) != owners[:1]
            or "APP_CYCLE" in log or "SUPERVISOR_SPAWN_FAILED" in log
            or log.count("SUPERVISOR_SPAWNED") != 1 or log.count("WAITING_FOR_MEDIA") != 1):
        raise ValueError("Unexpected HMI, factory adapter or supervisor session")
    workers = re.findall(r"^\d+ pid=(\d+) tid=(\d+) WORKER_ALIVE 0$", log, re.M)
    spawns = re.findall(r"^\d+ pid=(\d+) tid=(\d+) SUPERVISOR_SPAWNED (\d+)$", log, re.M)
    if len(workers) != 1 or workers[0][0] != hmis[0] or spawns != [(*workers[0], owners[0])]:
        raise ValueError("Expected one supervisor start and one worker heartbeat")
    if re.findall(r"NBT_KEYBOARD_EVENT_POSTED number=\d+ key=(\d+) ", log) != ["13", "14"]:
        raise ValueError("Missing iDrive events after reload")
    frames = []
    for name in ("before", "down", "up"):
        with Image.open(out / (name + ".png")) as frame:
            frames.append(hashlib.sha256(frame.convert("RGB").tobytes()).hexdigest())
    if frames[0] != frames[2] or frames[0] == frames[1]:
        raise ValueError("Menu did not respond after reload")
    return dict(hmi=hmis[0], owner=owners[0], responses=replies, states=states, frames=frames)
