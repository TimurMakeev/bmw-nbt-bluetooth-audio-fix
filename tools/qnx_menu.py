"""Capture a baseline Down/Up sequence in a separate unmodified NBT guest."""
import argparse
from contextlib import contextmanager, nullcontext
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from unittest.mock import patch


@contextmanager
def restart_renderer(runner):
    """Each HMI creates new DMA queues. Reconnect the private renderer in the gap."""
    native = runner.NativeSocketRendererBridge
    classify = runner.classify_hmi
    bridge = None

    class Bridge:
        def __init__(self, *args, **kwargs):
            nonlocal bridge
            bridge = self
            self.args, self.kwargs = args, kwargs
            self.current = native(*args, **kwargs)

        def __getattr__(self, name):
            return getattr(self.current, name)

    def observe(serial, *args, **kwargs):
        nonlocal bridge
        if bridge is not None and "HMI_PROBE_REAPED " in serial:
            bridge.current.stop()
            bridge.current = native(*bridge.args, **bridge.kwargs)
            bridge.current.start()
            bridge = None
            print("Private renderer reconnected", flush=True)
        return classify(serial, *args, **kwargs)

    with (patch.object(runner, "NativeSocketRendererBridge", Bridge),
          patch.object(runner, "classify_hmi", observe)):
        yield


@contextmanager
def smp_profile(runner):
    """Adapt the viewer's two single-CPU defaults for this invocation only."""
    original_process = runner.subprocess

    def prepare(boot, source, output, apic_hz):
        return boot.make_envelope(source, output, provide_memory=True, memory_layout="nbt-map",
                                  startup_max_cpus=2, qemu_clock_adapter=True, qemu_apic_hz=apic_hz)

    class GuestProcess:
        def __getattr__(self, name):
            return getattr(original_process, name)

        def Popen(self, cmd, *args, **kwargs):
            if Path(cmd[0]).name == "qemu-system-x86_64.exe":
                if cmd[cmd.index("-nic") + 1] != "none" or cmd[cmd.index("-smp") + 1] != "1":
                    raise ValueError("Unexpected viewer QEMU profile")
                cmd[cmd.index("-smp") + 1] = "2"
            return original_process.Popen(cmd, *args, **kwargs)

    with (patch.object(runner, "prepare_boot_image", prepare),
          patch.object(runner, "subprocess", GuestProcess())):
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--ifs", type=Path, required=True)
    args = parser.parse_args()
    capture(args.emulator, args.ifs)


def capture(emulator, image, *, plugin=False, out=None, lifecycle=False, monitor=None):
    work = emulator.resolve(strict=True) / "work"
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(work / "graphics-port" / name) for name in ("hmi-runner", "native-controls")]
    import run_hmi
    from session import NativeInputSession
    from PIL import Image

    base = Path(__file__).resolve().parents[1] / ".local"
    base.mkdir(exist_ok=True)
    out = out or Path(tempfile.mkdtemp(prefix="menu-", dir=base))
    stop = threading.Event()
    print("Private frames and logs:", out, flush=True)
    phases = ["first", "killed", "second"] if plugin else [""]
    if lifecycle:
        phases = ["original", "restarted"]

    def record(info):
        folder = Path(info["run_directory"])

        def log():
            serial = folder / "serial_com1.log"
            return serial.read_text(errors="replace") if serial.exists() else ""

        def connect():
            end = threading.Event()
            session = NativeInputSession(info, end, button_hold_seconds=.020,
                                         button_release_gap_seconds=0)
            session.start()
            return session, end

        controller, disconnect = connect()
        try:
            while not controller.ready:
                if stop.wait(.25) or (plugin and "HMI_PROBE_DONE" in log()):
                    return
            started = time.monotonic()
            for phase in phases:
                if phase == "restarted":
                    # Advertise the display and input devices to the new HMI.
                    while "HMI_PROBE_REAPED " not in log():
                        if "HMI_PROBE_DONE" in log() or stop.wait(.1):
                            return
                    disconnect.set()
                    controller.join()
                    if stop.wait(1):
                        return
                    controller, disconnect = connect()
                if phase:
                    while not controller.ready or "HMI_PROBE_" + phase.upper() not in log():
                        if "HMI_PROBE_DONE" in log() or stop.wait(.1):
                            return
                for action in ("before", "down", "up"):
                    if action != "before":
                        controller.action(action)
                    if stop.wait(1.5 if plugin else 2):
                        return
                    name = (phase + "-" if phase else "") + action
                    with Image.open(folder / "frame.ppm") as frame:
                        frame.save(out / (name + ".png"))
                    print(f"{time.monotonic()-started:.2f}s {name}", flush=True)
            if plugin:
                while "HMI_PROBE_DONE" not in log() and not stop.wait(.2):
                    pass
        finally:
            stop.set()
            disconnect.set()
            controller.join()

    workers = []

    def ready(info):
        worker = (threading.Thread(target=monitor, args=(info, stop, out)) if monitor
                  else threading.Thread(target=record, args=(info,)))
        workers.append(worker)
        worker.start()

    # Isolate the renderer's scratch files and boot cache from the live viewer.
    # The Windows QEMU serial backend needs an ASCII path for absolute names.
    scratch = out if str(out).isascii() else work
    with (tempfile.TemporaryDirectory(prefix="nbt-menu-", dir=scratch) as temp,
          patch.object(run_hmi, "HERE", Path(temp)),
          monitor.bind(run_hmi) if hasattr(monitor, "bind") else nullcontext(),
          restart_renderer(run_hmi) if lifecycle else nullcontext(),
          smp_profile(run_hmi) if plugin else nullcontext()):
        renderer = shutil.copy2(work / "bridge-v2/host/nbt-glhost-v2.exe", temp)
        try:
            result = run_hmi.run(image, seconds=420 if plugin else 120, input_port=0, virtio_port=1,
                                 input_virtio=True, keyboard_hal=True, instruction_counting=False,
                                 stop_event=stop, on_ready=ready, idle_sleep=True, capture_protocol=False,
                                 retain_boot_image=False, accelerator="whpx", direct_renderer=True,
                                 block_publication=True, dma_transport=True, renderer_path=renderer)
        finally:
            stop.set()
            for worker in workers:
                worker.join()
            for log in Path(temp).glob("runs/*/*.log"):
                shutil.copy2(log, out)
        print(result["stop_reason"], result.get("collector_error"), result["hmi"])
    if plugin:
        return result
    if not all((out / (key + ".png")).exists() for key in ("before", "down", "up")):
        raise SystemExit("Incomplete baseline capture")


if __name__ == "__main__":
    main()
