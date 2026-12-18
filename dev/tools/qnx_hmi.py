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


def prepare(source, work, out, lifecycle=None, *, manager=False, sleep=False):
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
    if sleep:
        command = command.replace(b"/probe/hmi.sh watch", b"/probe/nap.sh watch")
    if manager:
        if lifecycle:
            raise ValueError("Manager test requires the unchanged plugin manifest")
        from qnx_manager import verify_profile
        verify_profile(contents(data, entries["boot/bin/HmiMain3D"]), ROOT / "app/autostart")
        command = command.replace(b"/probe/hmi.sh watch", b"/probe/bmw.sh watch")
    if lifecycle:
        # The guest shell remains the parent of both HMI instances.
        command = b"/boot/bin/sh /probe/lifecycle.sh; echo HMI_PROBE_DONE $?"
    if len(command) > end - start:
        raise ValueError("No space for HMI probe in startup record")
    boot = work / "startup.bin"
    boot.write_bytes(startup[:start] + command.ljust(end - start) + startup[end:])
    additions = {"probe/hmi.sh": ROOT / "dev/tools/qnx_hmi.sh",
                 "probe/mock_media": ROOT / "dev/tools/qnx_fixture.sh",
                 "fs/sda0/bin/cksum": ROOT / "dev/tools/qnx_fixture.sh"}
    if sleep:
        additions["probe/nap.sh"] = ROOT / "dev/tools/qnx_sleep.sh"
        for name in ("cmp", "grep"):
            additions["fs/sda0/bin/" + name] = ROOT / "dev/tools/qnx_fixture.sh"
    if manager:
        additions["probe/bmw.sh"] = ROOT / "dev/tools/qnx_manager.sh"
        additions["probe/qnx_instance"] = ROOT / "dev/build/qnx_instance"
    for name in ("supervisor", "boot.sh"):
        additions["probe/" + name] = ROOT / "app/autostart" / name
    for name in ("libNbtBtAudioPatch.so", "NbtBtAudioPatch.manifest", "NbtBtAudioPatch.xml",
                 "NbtBtAudioPatch_ALL_Images.zip", "NbtBtAudioPatch_ALL_Texts.zip"):
        additions["probe/plugin/" + name] = ROOT / "app/autostart" / name
    if lifecycle:
        key = "probe/plugin/NbtBtAudioPatch.manifest"
        manifest = additions[key].read_bytes()
        if manifest.count(b"libNbtBtAudioPatch.so") != 1:
            raise ValueError("Unexpected plugin manifest")
        additions[key] = work / "NbtBtAudioPatch.manifest"
        additions[key].write_bytes(manifest.replace(b"libNbtBtAudioPatch.so", b"lifecycle.so"))
        additions["probe/plugin/lifecycle.so"] = lifecycle
        script = (ROOT / "dev/tools/qnx_lifecycle.sh").read_bytes()
        additions["probe/lifecycle.sh"] = work / "lifecycle.sh"
        additions["probe/lifecycle.sh"].write_bytes(script.replace(b"@HMI_COMMAND@", launch + sep))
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
    frames = check_frames(out, ("first", "killed", "second"))
    return dict(hmi=hmi, launches=launches, keys=[key for _, key in events if key], frames=frames)


def check_frames(out, phases):
    from PIL import Image
    frames = {}
    for phase in phases:
        for action in ("before", "down", "up"):
            name = phase + "-" + action
            with Image.open(out / (name + ".png")) as frame:
                if frame.size != (1280, 480):
                    raise ValueError("Incomplete frame")
                frames[name] = hashlib.sha256(frame.convert("RGB").tobytes()).hexdigest()
            expected = phases[0] + ("-down" if action == "down" else "-before")
            if frames[name] != frames[expected]:
                raise ValueError("Inspect unexpected frame: " + name)
    if frames[phases[0] + "-down"] == frames[phases[0] + "-before"]:
        raise ValueError("Menu did not change")
    return frames


def validate_lifecycle(out):
    log = (out / "serial_com1.log").read_text(errors="replace")
    launches = re.findall(r"^HMI_PROBE_LAUNCH (\d+) (\d+)$", log, re.M)
    if [n for n, _ in launches] != ["1", "2"]:
        raise ValueError("Expected two HMI launches")
    old, new = [pid for _, pid in launches]
    snapshots = re.findall(r"^HMI_PROBE_SNAPSHOT (\w+) (\d+)\n(.*?)^SUPERVISOR_RUNNING pid=(\d+)$",
                           log, re.M | re.S)
    if [s[0] for s in snapshots] != ["original", "gap", "restarted", "stable"]:
        raise ValueError("Incomplete process snapshots")
    owner = snapshots[0][1]
    if len({old, new, owner}) != 3:
        raise ValueError("Unexpected PID reuse")
    for (phase, claimed, listing, locked), expected in zip(snapshots, [[old], [], [new], [new]]):
        hmis = re.findall(r"^\s*(\d+) /boot/bin/HmiMain3D\b", listing, re.M)
        observers = re.findall(r"^\s*(\d+) .*?/NbtBtAudioPatch/boot\.sh --supervised\b", listing, re.M)
        if hmis != expected or observers != [owner] or claimed != owner or locked != owner:
            raise ValueError("Unexpected HMI or supervisor ownership in " + phase)
    cycle = ["BEGIN 0"]
    for i in range(1, 4):
        cycle.extend([f"CREATED {i}", f"DUPLICATE_REFUSED {i}"])
        if i < 3:
            cycle.extend([f"DESTROY_RETURNED {i}", f"RESIDENT {i}"])
    expected = [f"APP_CYCLE {pid} {event}" for pid in (old, new) for event in cycle]
    if re.findall(r"^APP_CYCLE .+$", log, re.M) != expected:
        raise ValueError("Factory cycle incomplete or unexpected extra callback")
    workers = re.findall(r"^\d+ pid=(\d+) tid=(\d+) WORKER_ALIVE 0$", log, re.M)
    spawns = re.findall(r"^\d+ pid=(\d+) tid=(\d+) SUPERVISOR_SPAWNED (\d+)$", log, re.M)
    if ([pid for pid, _ in workers] != [old, new] or spawns != [(old, workers[0][1], owner)]
            or "SUPERVISOR_SPAWN_FAILED" in log or log.count("SUPERVISOR_SPAWNED") != 1
            or re.findall(r"^AUTOSTART_V2_ENTRY pid=(\d+)$", log, re.M) != [owner]
            or log.count("WAITING_FOR_MEDIA") != 1):
        raise ValueError("Unexpected worker, supervisor launch or boot session")
    events = re.findall(r"^(HMI_PROBE_(?:ORIGINAL|REAPED|RESTARTED|DONE) .+)$"
                        r"|^NBT_KEYBOARD_EVENT_POSTED number=\d+ key=(\d+) ", log, re.M)
    if [marker or key for marker, key in events] != [
            f"HMI_PROBE_ORIGINAL {old}", "13", "14", f"HMI_PROBE_REAPED {old} 137",
            f"HMI_PROBE_RESTARTED {new}", "13", "14", "HMI_PROBE_DONE 0"]:
        raise ValueError("Missing HMI restart or input events")
    return dict(workers=workers, owner=owner, cycles=expected,
                frames=check_frames(out, ("original", "restarted")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--ifs", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lifecycle", type=Path, help="Guest-only factory adapter (.so)")
    mode.add_argument("--manager", action="store_true", help="BMW HMIControl, original plugin and manifest")
    mode.add_argument("--sleep", action="store_true", help="Three simulated display and VM suspend cycles")
    args = parser.parse_args()
    verify()
    emulator = args.emulator.resolve(strict=True)
    sys.path.insert(0, str(emulator / "tools"))
    base = ROOT / ".local"
    base.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="hmi-", dir=base))
    print(out, flush=True)
    scratch = out if str(out).isascii() else emulator / "work"
    monitor = None
    if args.sleep:
        import qnx_sleep
        monitor = qnx_sleep.Cycles()
    if args.manager:
        import qnx_manager
        monitor = qnx_manager.monitor
    with tempfile.TemporaryDirectory(prefix="nbt-hmi-", dir=scratch) as tmp:
        image = prepare(args.ifs.resolve(strict=True), Path(tmp), out, args.lifecycle,
                        manager=args.manager, sleep=args.sleep)
        result = capture(emulator, image, plugin=True, out=out, lifecycle=bool(args.lifecycle),
                         monitor=monitor)
    log = (out / "serial_com1.log").read_text(errors="replace")
    print("\n".join(s for s in log.splitlines() if re.search(
        "HMI_PROBE|APP_CYCLE|SUPERVISOR_|WORKER_ALIVE|NbtBtAudioPatch|WAITING_FOR_MEDIA|KEYBOARD_EVENT_POSTED", s)))
    if ("HMI_PROBE_DONE 0" not in log or result["stop_reason"] != "requested_stop"
            or result.get("collector_error") or result["hmi"]["loader_fatal"]
            or result["hmi"]["crash_signal"] or result["hmi"]["exit_code"] is not None):
        raise SystemExit("HMI probe incomplete")
    if args.sleep:
        evidence = qnx_sleep.validate_sleep(out)
        marker = "HMI_SLEEP_SIMULATION_OK"
    elif args.manager:
        evidence = qnx_manager.validate_manager(out)
        marker = "BMW_MANAGER_RELOAD_OK"
    else:
        evidence = validate_lifecycle(out) if args.lifecycle else validate(out)
        marker = "HMI_LIFECYCLE_OK" if args.lifecycle else "HMI_PLUGIN_RESTART_AND_MENU_OK"
    (out / "evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(marker)


if __name__ == "__main__":
    main()
