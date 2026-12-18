"""Boot an isolated, diskless QNX probe using a local BMW NBT Emulator checkout."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))
sys.dont_write_bytecode = True
from validate import elf
from verify_bundle import main as verify

STARTUP = "proc/boot/.startupscript"
BASELINE = "544ecfdf607c6d2e30a68b1b6e976ede97917231"
PIN_MARKERS = ["PLUGIN_NOLOAD_PIN_OK_FACTORY_NOT_TESTED", "PLUGIN_LINKAGE_OK_FACTORY_NOT_TESTED"]
PROBES = {
    "supervisor": ["SUPERVISOR_LOCK_EXEC_SELFTEST_OK"],
    "ram": ["SELFTEST_OK"],
    "loader": PIN_MARKERS,
    "debug": PIN_MARKERS,
    "relative": PIN_MARKERS,
    "v2_on_v1": PIN_MARKERS,
    "negative_loader": ["INVALID_PLUGINS_REJECTED"],
    "lock_cycle": ["LOCK_CYCLE_OK"],
    "refusal": ["PACKAGE_REFUSED"],
    "simulation": ["SIMULATION_OK"],
}


def contents(data, entry):
    pos = entry["absolute_offset"]
    return data[pos:pos + entry["size"]]


def prepare(source, out):
    from inspect_nbt_ifs import find_imagefs
    from repack_nbt_ifs import repack

    data = source.read_bytes()
    files = {e["path"]: e for e in find_imagefs(data)["entries"]}
    startup = contents(data, files[STARTUP])
    # Keep the binary QNX startup record framing, argv and environment intact.
    start = startup.index(b"echo ORIGINAL_QNX_SHELL_RUNNING")
    end = startup.index(b"\0", start)
    command = startup[start:end]
    prefix, sep, _ = command.partition(b"/boot/bin/slogger;")
    if not sep or b"/boot/bin/pipe &" not in prefix:
        raise ValueError("Unexpected emulator startup profile")
    command = prefix + b"/boot/bin/sh /probe/run.sh"
    if len(command) > end - start:
        raise ValueError("No room in QNX startup record")
    boot = out / "startup.bin"
    boot.write_bytes(startup[:start] + command.ljust(end - start) + startup[end:])
    additions = {
        "probe/run.sh": Path(__file__).with_name("qnx_probe.sh"),
        "probe/ram_patch.experimental": ROOT / "app/ram_patch.experimental",
    }
    for name in ("supervisor", "loader_check", "libNbtBtAudioPatch.so", "boot.sh"):
        additions["probe/" + name] = ROOT / "app/autostart" / name

    def baseline(name):
        return subprocess.check_output(["git", "show", BASELINE + ":" + name], cwd=ROOT)

    hashes = json.loads(baseline("autostart/manifest.json"))["files"]
    for name in ("ram_patch.experimental", "autostart/loader_check", "autostart/libNbtBtAudioPatch.so"):
        payload = baseline(name)
        if hashlib.sha256(payload).hexdigest() != hashes[name]:
            raise ValueError("Baseline checksum mismatch: " + name)
        path = out / ("v1-" + Path(name).name)
        path.write_bytes(payload)
        additions["probe/" + path.name] = path
    # In this profile /bin points to an incomplete /fs/sda0/bin.
    for name in ("sh", "sleep", "mv", "cp", "rm"):
        tool = out / name
        tool.write_bytes(contents(data, files["boot/bin/" + name]))
        additions["fs/sda0/bin/" + name] = tool
    # These stand-ins only support the specific text fixtures used below.
    fixture = Path(__file__).with_name("qnx_fixture.sh")
    for name in ("cksum", "cmp", "grep"):
        additions["fs/sda0/bin/" + name] = fixture
    additions["probe/mock_media"] = fixture
    plugin = elf(additions["probe/libNbtBtAudioPatch.so"])
    required = {s["name"] for s in plugin["symbols"] if not s["defined"] and s["binding"] == 1}
    for name in ("libc.so.3", "libAppFramework.A.so", "libCoreFramework.A.so"):
        path = out / name
        path.write_bytes(contents(data, files["boot/lib/" + name]))
        exported = {s["name"] for s in elf(path)["symbols"] if s["defined"] and s["binding"]}
        print(name, "matches", len(required & exported), "imports", hashlib.sha256(path.read_bytes()).hexdigest())
        required -= exported
    print("Unresolved strong imports:", sorted(required))
    del data
    image = out / "probe.ifs"
    report = repack(source, image, {STARTUP: boot}, additions, add_mode=0o755)
    (out / "manifest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("IFS SHA256", report["source_sha256"], "->", report["output_sha256"], flush=True)
    return image


def run(emulator, image, out, cpus):
    import boot_experiment
    from run_hmi import virtual_apic_frequency
    apic = virtual_apic_frequency("whpx")
    print("WHPX APIC Hz", apic, flush=True)
    kernel = out / "probe.elf"
    # QNX only privatizes the shared text page on this guest in SMP mode.
    # Match both CPU counts. The helper must still refuse any shared page.
    boot_experiment.make_envelope(image, kernel, provide_memory=True, memory_layout="nbt-map",
                                  startup_max_cpus=cpus, qemu_clock_adapter=True, qemu_apic_hz=apic)
    qemu = emulator / "work/emulation-tools/qemu-portable/qemu-system-x86_64.exe"
    serial = out / "serial.log"
    args = [str(qemu), "-machine", "pc", "-accel", "whpx,kernel-irqchip=on", "-cpu", "qemu32",
            "-m", "512M", "-smp", str(cpus), "-kernel", kernel.name, "-display", "none",
            "-serial", "file:serial.log", "-monitor", "none", "-nic", "none", "-no-reboot"]
    with (out / "qemu.log").open("wb") as log:
        child = subprocess.Popen(args, cwd=out, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 145
            while child.poll() is None and time.monotonic() < deadline:
                if serial.exists() and b"PROBE_DONE" in serial.read_bytes():
                    break
                time.sleep(0.25)
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=10)
    print((out / "qemu.log").read_text(errors="replace")[-800:])
    lines = serial.read_text(errors="replace").splitlines() if serial.exists() else []
    print("\n".join(line for line in lines if line.startswith(("RESULT ", "PROBE_", "CPU:", "APPLY ",
                  "SELFTEST", "PLUGIN_", "SUPERVISOR_", "LOCK_", "PACKAGE_", "PRIVATE_CODE_PAGE", "SIM"))))
    if not any(line.startswith(f"Processor{cpus}:") for line in lines):
        print("Requested CPU topology not observed in pidin info")
        return False
    return check_results(lines)


def check_results(lines):
    # A marker from a later control (e.g. the V1 loader) cannot satisfy V2.
    pending = set(PROBES)
    section = []
    for line in lines:
        if line == "PROBE_DONE":
            return not pending
        if not line.startswith("RESULT "):
            section.append(line)
            continue
        fields = line.split()
        if len(fields) != 3:
            return False
        _, name, code = fields
        if name in PROBES:
            if name not in pending or code != "0" or not all(m in section for m in PROBES[name]):
                return False
            pending.remove(name)
        section.clear()
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--ifs", type=Path, required=True)
    parser.add_argument("--cpus", type=int, choices=(1, 2), default=2,
                        help="Use 2 for SMP. A single CPU reproduces the shared-page refusal.")
    args = parser.parse_args()
    verify()
    emu = args.emulator.resolve(strict=True)
    sys.path[:0] = [str(emu / "tools"), str(emu / "outputs/NBT_emulation_research"),
                    str(emu / "work/graphics-port/hmi-runner")]
    base = ROOT / ".local"
    base.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="qnx-", dir=base))
    print("Private logs:", out, flush=True)
    with tempfile.TemporaryDirectory(dir=out) as work:
        image = prepare(args.ifs.resolve(strict=True), Path(work))
        (Path(work) / "manifest.json").replace(out / "manifest.json")
        try:
            passed = run(emu, image, Path(work), args.cpus)
        finally:
            for name in ("serial.log", "qemu.log"):
                path = Path(work) / name
                if path.exists():
                    path.replace(out / name)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
