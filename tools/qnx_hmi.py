"""Load the shipped plugin through HmiMain3D in a disposable viewer profile."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile

from qnx_menu import capture
from qnx_probe import ROOT, STARTUP, contents, verify


def prepare(source, work, out):
    from inspect_nbt_ifs import find_imagefs
    from repack_nbt_ifs import repack

    data = source.read_bytes()
    entries = {e["path"]: e for e in find_imagefs(data)["entries"]}
    startup = contents(data, entries[STARTUP])
    start = startup.index(b"echo HMI_ORIGINAL_RUN_TEST;")
    end = startup.index(b"\0", start)
    launch, sep, _ = startup[start:end].partition(b"hmi_probe_pid=$!;")
    if not sep or b"/boot/bin/HmiMain3D " not in launch:
        raise ValueError("Unexpected guest startup")
    # Keep the emulator's original HMI command, library paths and environment.
    command = (b"/boot/bin/sh /probe/hmi.sh stage || exit 2; " + launch + sep +
               b" /boot/bin/on -p 13 /boot/bin/sh /probe/hmi.sh watch $hmi_probe_pid; "
               b"wait $hmi_probe_pid; echo HMI_RUN_EXIT=$?")
    if len(command) > end - start:
        raise ValueError("No space for HMI probe in startup record")
    boot = work / "startup.bin"
    boot.write_bytes(startup[:start] + command.ljust(end - start) + startup[end:])
    additions = {"probe/hmi.sh": ROOT / "tools/qnx_hmi.sh",
                 "probe/mock_media": ROOT / "tools/qnx_fixture.sh",
                 "fs/sda0/bin/cksum": ROOT / "tools/qnx_fixture.sh"}
    for name in ("supervisor", "boot.sh"):
        additions["probe/" + name] = ROOT / "autostart" / name
    for name in ("libNbtBtAudioPatch.so", "NbtBtAudioPatch.manifest", "NbtBtAudioPatch.xml",
                 "NbtBtAudioPatch_ALL_Images.zip", "NbtBtAudioPatch_ALL_Texts.zip"):
        additions["probe/plugin/" + name] = ROOT / "autostart" / name
    for name in ("sh", "sleep", "mv", "cp", "rm"):
        path = work / name
        path.write_bytes(contents(data, entries["boot/bin/" + name]))
        additions["fs/sda0/bin/" + name] = path
    del data
    image = work / "hmi.ifs"
    manifest = repack(source, image, {STARTUP: boot}, additions, add_mode=0o755)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("HMI image", manifest["output_sha256"], flush=True)
    return image


def validate(out):
    """Require guest-side ownership and actual frame changes in all three phases."""
    from PIL import Image
    log = (out / "serial_com1.log").read_text(errors="replace")

    def marker(name):
        values = re.findall(r"^HMI_PROBE_" + name + r" (\d+)$", log, re.M)
        if len(values) != 1:
            raise ValueError("Missing or duplicate marker: " + name)
        return int(values[0])

    hmi, first, killed, second, stable, done = map(marker, (
        "PID", "FIRST", "KILLED", "SECOND", "STABLE", "DONE"))
    if done or first != killed or second != stable or len({hmi, first, second}) != 3:
        raise ValueError("Inconsistent HMI/supervisor lifecycle")
    launches = re.findall(r"^(\d+) pid=(\d+) tid=(\d+) SUPERVISOR_SPAWNED (\d+)$", log, re.M)
    heartbeats = re.findall(r"^\d+ pid=(\d+) tid=(\d+) WORKER_ALIVE 0$", log, re.M)
    if ([int(row[3]) for row in launches] != [first, second]
            or {int(row[1]) for row in launches} != {hmi}
            or heartbeats != [(str(hmi), launches[0][2])]
            or launches[0][2] != launches[1][2]
            or f"SUPERVISOR_RUNNING pid={second}" not in log.splitlines()
            or "SUPERVISOR_SPAWN_FAILED" in log
            or not re.search(rf"^\s*{hmi}\s+/boot/bin/HmiMain3D\b", log, re.M)):
        raise ValueError("Cannot attribute both supervisor starts to one live HMI worker")
    entries = re.findall(r"^AUTOSTART_V2_ENTRY pid=(\d+)$", log, re.M)
    if list(map(int, entries)) != [first, second] or log.count("WAITING_FOR_MEDIA") != 2:
        raise ValueError("Expected two distinct boot.sh sessions waiting for media")
    events = re.findall(r"^(HMI_PROBE_(?:FIRST|KILLED|SECOND|STABLE)|SUPERVISOR_STOPPED)\b"
                        r"|^NBT_KEYBOARD_EVENT_POSTED number=\d+ key=(\d+) ", log, re.M)
    if [phase or key for phase, key in events] != [
            "HMI_PROBE_FIRST", "13", "14", "SUPERVISOR_STOPPED",
            "HMI_PROBE_KILLED", "13", "14", "HMI_PROBE_SECOND", "13", "14", "HMI_PROBE_STABLE"]:
        raise ValueError("Expected Down/Up during each supervisor phase")
    frames = {}
    for phase in ("first", "killed", "second"):
        for action in ("before", "down", "up"):
            name = phase + "-" + action
            with Image.open(out / (name + ".png")) as frame:
                if frame.size != (1280, 480):
                    raise ValueError("Incomplete frame")
                frames[name] = hashlib.sha256(frame.convert("RGB").tobytes()).hexdigest()
            expected = "first-down" if action == "down" else "first-before"
            if frames[name] != frames[expected]:
                raise ValueError("Inspect unexpected frame: " + name)
    if frames["first-down"] == frames["first-before"]:
        raise ValueError("Menu did not change")
    return dict(hmi=hmi, launches=launches, keys=[key for _, key in events if key], frames=frames)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--ifs", type=Path, required=True)
    args = parser.parse_args()
    verify()
    emulator = args.emulator.resolve(strict=True)
    sys.path.insert(0, str(emulator / "tools"))
    base = ROOT / ".local"
    base.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="hmi-", dir=base))
    print(out, flush=True)
    scratch = out if str(out).isascii() else emulator / "work"
    with tempfile.TemporaryDirectory(prefix="nbt-hmi-", dir=scratch) as tmp:
        image = prepare(args.ifs.resolve(strict=True), Path(tmp), out)
        result = capture(emulator, image, plugin=True, out=out)
    log = (out / "serial_com1.log").read_text(errors="replace")
    print("\n".join(s for s in log.splitlines() if re.search(
        "HMI_PROBE|SUPERVISOR_|WORKER_ALIVE|NbtBtAudioPatch|WAITING_FOR_MEDIA|KEYBOARD_EVENT_POSTED", s)))
    if ("HMI_PROBE_DONE 0" not in log or result["stop_reason"] != "requested_stop"
            or result.get("collector_error") or result["hmi"]["loader_fatal"]
            or result["hmi"]["crash_signal"] or result["hmi"]["exit_code"] is not None):
        raise SystemExit("HMI probe incomplete")
    evidence = validate(out)
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print("HMI_PLUGIN_RESTART_AND_MENU_OK")


if __name__ == "__main__":
    main()
