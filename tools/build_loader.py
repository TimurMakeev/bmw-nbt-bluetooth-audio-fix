"""Standalone Windows cross-build for loader_check only. See docs/DEVELOPMENT.md."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from validate import elf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zig", type=Path, required=True)
    parser.add_argument("--openqnx", type=Path, required=True)
    args = parser.parse_args()
    zig = args.zig.resolve(strict=True)
    trunk = args.openqnx.resolve(strict=True) / "trunk"
    build = ROOT / "build"
    build.mkdir(exist_ok=True)

    def run(*cmd):
        subprocess.run([zig, *cmd], check=True, cwd=ROOT)

    def compile_c(src, obj):
        run("cc", "-target", "x86-freestanding-none", "-march=i686", "-O2", "-Wall",
            "-Wextra", "-Werror", "-fno-pic", "-fno-stack-protector", "-fno-builtin",
            "-D__QNXNTO__", "-D__X86__", "-D__LITTLEENDIAN__", "-D_QNX_SOURCE",
            "-isystem", trunk / "lib/c/public", "-isystem", trunk / "services/system/public",
            "-c", src, "-o", obj)

    # The stripped guest libc has no section headers for the host linker.
    # Supply import names only. No stub code is linked into the executable.
    with tempfile.TemporaryDirectory(dir=build) as work:
        tmp = Path(work)
        functions = "exit _init_libc alarm dlopen dlsym dlclose dlerror puts strcmp fprintf".split()
        stubs = "".join(f"void {n}(void){{__builtin_trap();}}\n" for n in functions)
        (tmp / "imports.c").write_text(stubs + "char _Stderr[80];\n", encoding="ascii")
        compile_c(tmp / "imports.c", tmp / "imports.o")
        compile_c(ROOT / "tools/loader_start.c", tmp / "start.o")
        compile_c(ROOT / "autostart/loader_check.c", tmp / "loader.o")
        link = ["ld.lld", "-m", "elf_i386", "--hash-style=sysv"]
        run(*link, "-shared", "-soname", "libc.so.3", tmp / "imports.o", "-o", tmp / "linkonly.so")
        output = tmp / "loader_check"
        run(*link, "-s", "--image-base=0x8048000", "--no-rosegment", "-z", "norelro",
            "--dynamic-linker=/usr/lib/ldqnx.so.2", tmp / "start.o", tmp / "loader.o",
            tmp / "linkonly.so", "-o", output)
        meta = elf(output)
        imports = {s["name"] for s in meta["symbols"] if s["name"] and not s["defined"]}
        if (meta["needed"] != ["libc.so.3"] or meta["interpreter"] != "/usr/lib/ldqnx.so.2"
                or imports != set(functions)):
            raise ValueError("Unexpected loader dependencies or libc imports")
        output.replace(build / "loader_check")
    print("Built build/loader_check. Test on QNX before release.")


if __name__ == "__main__":
    main()
