"""Capture a baseline Down/Up sequence in a separate unmodified NBT guest."""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile
import threading


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emulator", type=Path, required=True)
    parser.add_argument("--ifs", type=Path, required=True)
    args = parser.parse_args()
    work = args.emulator.resolve(strict=True) / "work"
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(work / "graphics-port" / name) for name in ("hmi-runner", "native-controls")]
    import run_hmi
    from session import NativeInputSession
    from PIL import Image

    base = Path(__file__).resolve().parents[1] / ".local"
    base.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="menu-", dir=base))
    stop = threading.Event()
    print("Review the three frames in", out, flush=True)

    def record(info):
        controller = NativeInputSession(info, stop, button_hold_seconds=.020,
                                        button_release_gap_seconds=0)
        controller.start()
        try:
            while not controller.ready:
                if stop.wait(.25):
                    return
            for action in ("before", "down", "up"):
                if action != "before":
                    controller.action(action)
                if stop.wait(2):
                    return
                with Image.open(Path(info["run_directory"]) / "frame.ppm") as frame:
                    frame.save(out / (action + ".png"))
        finally:
            stop.set()
            controller.join()

    workers = []

    def ready(info):
        worker = threading.Thread(target=record, args=(info,))
        workers.append(worker)
        worker.start()

    # Isolate the renderer's scratch files and boot cache from the live viewer.
    # The Windows QEMU serial backend needs an ASCII path for absolute names.
    scratch = out if str(out).isascii() else work
    with tempfile.TemporaryDirectory(prefix="nbt-menu-", dir=scratch) as temp:
        run_hmi.HERE = Path(temp)
        renderer = shutil.copy2(work / "bridge-v2/host/nbt-glhost-v2.exe", temp)
        try:
            result = run_hmi.run(args.ifs, seconds=120, input_port=0, virtio_port=1,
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
    if not all((out / (key + ".png")).exists() for key in ("before", "down", "up")):
        raise SystemExit("Incomplete baseline capture")


if __name__ == "__main__":
    main()
