"""Simulated display power transitions and retained-RAM pauses in a private QEMU."""
import hashlib
import json
from pathlib import Path
import re
import socket
import time
from unittest.mock import patch

from qnx_manager import hmi_owner

# SHA-256 over the unmodified 1280x480 menu's RGB pixels in this coding profile.
MULTIMEDIA = "f4eb2077a3d64e1f02887c8be124fac76dd3e43dbd752ce789b2682ea702c898"
RADIO = "f9c3755627d1c88509030afb46fabb5df9a5c3a4d661b26387b180cdd1cb0b33"


class Cycles:
    def bind(self, runner):
        # Reuse only this runner's QMP connection. It is idle during normal rendering.
        monitor = runner.QmpMonitor

        def connect(*args, **kwargs):
            self.qmp = monitor(*args, **kwargs)
            return self.qmp

        return patch.object(runner, "QmpMonitor", connect)

    def __call__(self, info, stop, out):
        from native_controls import MtpStream, NativeCcsPeripheral
        from PIL import Image
        folder = Path(info["run_directory"])
        serial = folder / "serial_com1.log"
        stream = MtpStream()
        device = None
        events = []
        start = time.monotonic()

        def record(*args):
            events.append([round(time.monotonic() - start, 3), *args])
            print("Cycle", *events[-1], flush=True)

        def pump(until, timeout=110):
            nonlocal device
            deadline = time.monotonic() + timeout
            while not until():
                if stop.is_set() or time.monotonic() > deadline:
                    raise TimeoutError("Guest did not reach next sleep checkpoint")
                try:
                    buf = conn.recv(65536)
                except TimeoutError:
                    continue
                if not buf:
                    raise ConnectionError("MTP closed")
                for packet in stream.feed(buf):
                    if device is None:
                        owner = hmi_owner(packet)
                        if owner:
                            device = NativeCcsPeripheral(owner, rotary_status_version=1)
                    if packet[2] == 0xfd and len(packet) == 8:
                        record("ack", packet[4], packet[5])
                    elif device:
                        for reply in device.on_native_packet(packet):
                            conn.sendall(reply)

        def wait(seconds):
            end = time.monotonic() + seconds
            pump(lambda: time.monotonic() >= end)

        def marker(name):
            def reached():
                log = serial.read_text(errors="replace") if serial.exists() else ""
                if name not in log and "HMI_PROBE_DONE " in log:
                    raise RuntimeError("Guest ended before " + name)
                return name in log
            pump(reached)

        def power(enabled, cycle):
            record("power", cycle, int(enabled))
            for packet in device.power_status(3 if enabled else 0) + device.monitor_status(enabled):
                conn.sendall(packet)
            wait(.6)
            for _ in range(35 if cycle == 0 else 5):
                conn.sendall(bytes.fromhex("00 08 fe 01 00 00 00 00"))
                wait(.35)
                if events[-1][1:] == ["ack", 0, int(enabled)]:
                    return
            raise RuntimeError(f"Input state did not follow display in cycle {cycle}")

        try:
            while not stop.is_set() and time.monotonic() - start < 30:
                try:
                    conn = socket.create_connection(("127.0.0.1", info["input_port"]), timeout=.05)
                    break
                except OSError:
                    stop.wait(.1)
            else:
                return
            with conn:
                pump(lambda: device and (folder / "frame.ppm").exists())
                conn.sendall(device.register_frames()[-1])
                wait(.45)
                power(True, 0)
                for cycle in (1, 2, 3):
                    marker(f"NAP_SLEEP {cycle}")
                    power(False, cycle)
                    self.qmp.command("stop")
                    try:
                        record("vm", cycle, self.qmp.command("query-status")["status"])
                        stop.wait(4)
                    finally:
                        self.qmp.command("cont")
                    record("vm", cycle, self.qmp.command("query-status")["status"])
                    marker(f"NAP_WAKE {cycle}")
                    power(True, cycle)
                    for name, key in (("before", None), ("down", 13), ("up", 14)):
                        if key:
                            conn.sendall(bytes((0, 8, 0xfe, 1, key, 0, 0, 1)))
                        wait(1.5)
                        # The orange highlight may still be moving at the first sample.
                        # Keep that sample and bound the extra wait to six polls.
                        expected = RADIO if name == "down" else MULTIMEDIA
                        for attempt in range(7):
                            if attempt:
                                wait(.25)
                            with Image.open(folder / "frame.ppm") as frame:
                                digest = hashlib.sha256(frame.convert("RGB").tobytes()).hexdigest()
                                if digest == expected or attempt == 6:
                                    frame.save(out / f"wake{cycle}-{name}.png")
                                    break
                                if not attempt:
                                    frame.save(out / f"early-{cycle}-{name}.png")
                                record("pending", cycle, name, digest)
                        record("frame", cycle, name)
                marker("HMI_PROBE_DONE ")
        finally:
            (out / "cycles.json").write_text(json.dumps(events, indent=2), encoding="ascii")
            stop.set()


def validate_sleep(out):
    from qnx_hmi import check_frames
    package = Path(__file__).resolve().parents[2] / "app/autostart"
    files = {row["path"]: row["sha256"] for row in json.loads((out / "manifest.json").read_text())["files"]}
    for path in ("boot.sh", "supervisor", "plugin/libNbtBtAudioPatch.so", "plugin/NbtBtAudioPatch.manifest"):
        if files.get("probe/" + path) != hashlib.sha256((package / Path(path).name).read_bytes()).hexdigest():
            raise ValueError("Guest package mismatch: " + path)
    if any("lifecycle" in path for path in files):
        raise ValueError("Unexpected lifecycle adapter")
    log = (out / "serial_com1.log").read_text(errors="replace")
    events = json.loads((out / "cycles.json").read_text())
    phases = ("wake1", "wake2", "wake3")
    frames = check_frames(out, phases)
    if frames["wake1-before"] != MULTIMEDIA or frames["wake1-down"] != RADIO:
        raise ValueError("Unexpected baseline menu")
    timeline = [e[1:] for e in events if e[1] in ("power", "vm", "frame")]
    expected = [["power", 0, 1]]
    for n in (1, 2, 3):
        expected.extend([["power", n, 0], ["vm", n, "paused"], ["vm", n, "running"],
                         ["power", n, 1], ["frame", n, "before"], ["frame", n, "down"],
                         ["frame", n, "up"]])
    if timeline != expected:
        raise ValueError("Missing power, pause, resume or menu checkpoint")
    pauses = [e[0] for e in events if e[1] == "vm"]
    durations = [round(end - start, 3) for start, end in zip(pauses[::2], pauses[1::2])]
    if min(durations) < 3.99:
        raise ValueError("Interrupted pause")

    checkpoints = re.findall(r"^NAP_CHECK (\d+) (\w+) (\d+) (\d+)$", log, re.M)
    order = [("0", "ready")] + [(n, state) for n in "123" for state in ("active", "idle")]
    if [(n, state) for n, state, _, _ in checkpoints] != order:
        raise ValueError("Incomplete guest checkpoints")
    hmi, owner = checkpoints[0][2:]
    if not re.search(r"NBT_KEYBOARD_CAPABILITY ready=1 .*display_enabled=1 ", log.partition("NAP_SLEEP 1")[0]):
        raise ValueError("No initial input readiness")
    sections = log.split("NAP_CHECK ")[1:]
    for checkpoint, section in zip(checkpoints, sections):
        if (checkpoint[2:] != (hmi, owner)
                or re.findall(r"^SUPERVISOR_RUNNING pid=(\d+)$", section, re.M) != [owner]
                or re.findall(r"^\s*(\d+) /boot/bin/HmiMain3D\b", section, re.M) != [hmi]
                or re.findall(r"^\s*(\d+) .*?/NbtBtAudioPatch/boot\.sh --supervised\b", section, re.M) != [owner]):
            raise ValueError("Unexpected HMI or supervisor at " + str(checkpoint))
    for n, section in enumerate(sections[:-1:2], 1):
        before, wake, after = section.partition(f"NAP_WAKE {n}\n")
        asleep = before.partition(f"NAP_SLEEP {n}\n")[2]
        if (not wake or not re.search(r"NBT_KEYBOARD_CAPABILITY ready=0 .*display_enabled=0 ", asleep)
                or not re.search(r"NBT_KEYBOARD_CAPABILITY ready=1 .*display_enabled=1 ", after)
                or re.findall(r"NBT_KEYBOARD_EVENT_POSTED number=\d+ key=(\d+) ", after) != ["13", "14"]):
            raise ValueError(f"Unconfirmed display/input transition in cycle {n}")
    launches = re.findall(r"^\d+ pid=(\d+) tid=\d+ SUPERVISOR_SPAWNED (\d+)$", log, re.M)
    states = ["WAITING_FOR_MEDIA"] + 3 * [
        "WAITING_FOR_STABLE_MEDIA", "PATCH_SESSION_RUNNING", "PATCH_SESSION_EXIT result=0",
        "RESTORED_WAITING_FOR_MEDIA", "WAITING_FOR_MEDIA"]
    if (launches != [(hmi, owner)] or "SUPERVISOR_SPAWN_FAILED" in log
            or re.findall(r"^\d+ pid=(\d+) tid=\d+ WORKER_ALIVE 0$", log, re.M) != [hmi]
            or re.findall(r"^AUTOSTART_V2_ENTRY pid=(\d+)$", log, re.M) != [owner]
            or re.findall(r"^wake-\d+$", log, re.M) != ["wake-1", "wake-2", "wake-3"]
            or [line for line in log.splitlines() if line in states] != states
            or "FAILED_GENERATION" in log or "HMI_PROBE_DONE 0" not in log):
        raise ValueError("Unexpected supervisor start, retry or synthetic session")
    return dict(hmi=hmi, owner=owner, pauses_seconds=durations, checkpoints=checkpoints, frames=frames)
