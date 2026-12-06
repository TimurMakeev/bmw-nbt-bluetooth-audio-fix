# Development

## Host-side tests

Use Python 3.10+ and run these from the repository root:

```bash
./setup.sh
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest test_host test_enet test_ssh_transport test_compatibility test_runner test_execution
.venv/bin/python -m unittest discover -s autostart -p 'test_*.py'
.venv/bin/python verify_bundle.py
```

If the default `python3` is older, select an installed newer interpreter, for
example `PYTHON=python3.12 ./setup.sh`. Tests use synthetic ELF files and mocked
services and a real loopback SSH server, never a vehicle. On Windows, use
`.venv/Scripts/python.exe` instead of `.venv/bin/python`. Unicorn executes the small instruction fragments
in an emulated x86 CPU. The shell tests rewrite all on-unit paths into temporary
local directories before exercising install, boot and disable.

The tests cover relocated signatures, ambiguous/changed code, timer linkage,
audio state/flags/speed, preserved stack and raw status, recovery after a lost SSH
response, partial installation, ownership refusal, checksum refusal, delayed
Bluetooth availability and disable during startup. They do not emulate QNX
procfs, HMI loading, Bluetooth transport or audible sound.

## Cross-platform host transport

`nbt.py` provides a Russian menu and subcommands. `bootstrap.py` creates the local
Python environment; `start.cmd` and `start.command` are thin launchers. The legacy
macOS `.command` entry points remain available.

`ssh_transport.py` uses [Paramiko Transport](https://docs.paramiko.org/en/stable/api/transport.html)
with a source-bound TCP socket, verified host keys and password authentication.
It drains stdout and stderr while sending input to avoid SSH-window deadlocks;
see the [channel flow-control documentation](https://docs.paramiko.org/en/stable/api/channel.html).
No SFTP subsystem or local OpenSSH multiplexing is required. A watchdog bounds
an unacknowledged exec request as well as a command that never exits. Only after checking
the server key does the client decrypt the bundled password for an identified
original NBT on port 22 as root. Other configurations use a hidden prompt.

`private_access.py` reads two separate records from `resources/`. Both are
included in the integrity manifest and marked binary in Git. Each uses AES-GCM
with a fresh nonce and a purpose-specific key derived entirely from public
inputs. This is reversible obfuscation. Shipping the program makes the
credentials recoverable. GCM detects corruption and swapped records, while
the manifest checks the complete download. Neither authenticates a modified
distribution. Missing or damaged records stop the operation. Legacy profile
keys and `.local/*.enc` files are never used. The portable build has no
dependency on the maintainer's personal master key.

`host.py` enumerates wired IPv4 addresses, masks and adapter indices on
macOS and Windows. The Windows implementation uses [Get-NetAdapter](https://learn.microsoft.com/en-us/powershell/module/netadapter/get-netadapter)
and [IP_UNICAST_IF](https://learn.microsoft.com/en-us/windows/win32/winsock/ipproto-ip-socket-options).
`enet.py` binds discovery, gateway diagnostics and SSH to the selected adapter.
Two 1.2-second discovery rounds are followed by bounded HSFZ requests. Only
TCP refusal triggers activation. The startup wait is 15 seconds, followed by
bounded authentication and QNX verification. No write is automatically replayed.
`patch_state.py` reads the installation markers, lock, process list and current
application log. The interactive menu keeps the verified transport and creates
a separate working directory for every action.

`test_enet.py` uses synthetic keys, a loopback HSFZ gateway, a Paramiko server
and simulated adapter discovery. The shipped records are checked locally
without sending them to the loopback servers. Keep personal keys, original
unlocker sources, SSH host records, vehicle data and working directories out
of releases. Review publication of the portable records with the owner.

The GitHub workflow tests Windows, macOS and Linux, including a real localhost
SSH server restricted to RSA/SHA-1, DH group 1 and AES-CBC to exercise original
NBT compatibility. Tests include binary transfers larger than the SSH window,
large concurrent stderr, changed/unknown keys, timeouts and wrong-OS refusal.
The QNX shell simulations are skipped on Windows and run on macOS/Linux; actual
installation scripts execute on the head unit, not in the host Windows shell.
The workflow also tests fresh bootstrap setup and native Windows/macOS launchers.

The original terminal-utility release changed only the host transport. Autostart
V2 also changes the native helper and HMI plugin; see [its validation limits](AUTOSTART_V2.md).
Actual vehicle operation with the Python transport still needs an ENET/SSH test.

## QNX binaries

The repository includes built project helpers for original NBT x86. Normal users
do not need a compiler. To build from source, supply a working QNX 6.5 x86 C/C++
cross-toolchain, its matching headers/startup objects and target link libraries.
Those external dependencies are not distributed or downloaded by this project.

```bash
export NBT_CC=i486-pc-nto-qnx6.5.0-gcc
export NBT_CXX=i486-pc-nto-qnx6.5.0-g++
export NBT_QNX_INCLUDE=/path/to/qnx65/target/qnx6/usr/include
export NBT_QNX_LIBDIR=/path/to/qnx65/x86/link-libraries
./build.sh
```

Paths above are placeholders. The compiler must already know how to find its
QNX startup objects, libgcc and system runtime. `build.sh` is a build recipe,
not an SDK installer. The distributed helper was built with a prepared GCC
cross-toolchain and target ABI-compatible link stubs. A different toolchain can
produce different binaries and must be audited and tested independently.

Build results are placed under ignored `build/`. The generated
`build/libAppFramework.A.so` is a **link-only stub**; never deploy it. At runtime,
the plugin uses the head unit's own `libAppFramework.A.so`. Do not deploy SDK
libraries or substitute this stub for a BMW library.

### Standalone loader build used for the Windows QNX retest

The small C-only probe can also be built without a complete SDK. This path
uses Zig 0.13.0 (Clang/LLD), an external header tree and the project's
[minimal i386 entry point](../tools/loader_start.c). It is specific to this
probe, which uses no constructors. The full SDK build above uses the normal CRT.
The tested external header revision was `cc95df3543a1c481d4f8ad387e29f0d1ff0c87fe`
of [OpenQNX](https://github.com/vocho/openqnx), with `trunk/lib/c/public` and
`trunk/services/system/public` available locally. Supply your own permitted
checkout. No third-party headers or guest libraries are included.

```powershell
py -3.13 -B tools\build_loader.py --zig .local\devtools\ziglang\zig.exe --openqnx .local\openqnx
Get-FileHash build\loader_check
```

The temporary import library only describes the guest libc symbols used by
the probe. Check their presence and the 80-byte `_Stderr` copy relocation
against the target libc before using this build on a different system.
Only `build/loader_check` is a deployable output. After replacing the probe
and sealing the package, run the [isolated guest checks](NBT_EMULATOR_RESULTS.md).

After reviewing/testing a new build, copy only these project payloads:

```bash
cp build/ram_patch.experimental build/status_trace.experimental .
cp build/libNbtBtAudioPatch.so build/loader_check build/fs_util build/supervisor autostart/
.venv/bin/python seal_bundle.py
.venv/bin/python verify_bundle.py
```

`seal_bundle.py` regenerates integrity manifests. It does not certify
compatibility, perform an on-car test, or justify bypassing an integrity failure
in a downloaded release. A changed helper invalidates an older successful
vehicle-test receipt; repeat the RAM test before installing autostart.

### Read-only instance observer for BMW HMIControl

Use the same Windows toolchain and header tree as for the loader probe.
The following command builds only `build/qnx_instance`. This separate guest
process opens the test HMI address space read-only. It checks the executable
and plugin mapping and reports three values from the V2 plugin once per second.
It never calls the factory. The normal release bundle contains no observer.

```powershell
py -3.13 -B tools\build_loader.py --zig .local\devtools\ziglang\zig.exe --openqnx .local\openqnx --instance
```

The [host test](../tools/qnx_manager.py) checks the HMI and plugin SHA-256
before building the IFS. The V2 ELF symbol table puts `instance`,
`worker_started` and `pinned_image` at offsets `0x2488`, `0x248c` and
`0x2490`. Recheck the layout and the firmware's HMIControl interface for any
new build. See the [QNX results and commands](NBT_EMULATOR_RESULTS.md).

### Disposable HMI lifecycle adapter

Use the same Zig and OpenQNX headers described above. The adapter resolves
libc imports inside HMI. It has no startup code or BMW implementation.
Build it in the ignored test directory and pass it only to the disposable
[QNX profile](NBT_EMULATOR_RESULTS.md). Keep it out of the release bundle.

```powershell
New-Item -ItemType Directory -Force .local | Out-Null
$z = '.local\devtools\ziglang\zig.exe'
& $z cc -target x86-freestanding-none -march=i686 -O2 -Wall -Wextra -Werror `
  -fPIC -fno-stack-protector -fno-builtin -D__QNXNTO__ -D__X86__ -D__LITTLEENDIAN__ `
  -D_QNX_SOURCE -isystem .local/openqnx/trunk/lib/c/public `
  -isystem .local/openqnx/trunk/services/system/public `
  -c tools/qnx_lifecycle.c -o .local/lifecycle.o
if ($LASTEXITCODE) { throw 'Adapter compilation failed' }
& $z ld.lld -m elf_i386 --hash-style=sysv -shared -s --no-rosegment -z norelro `
  .local/lifecycle.o -o .local/lifecycle.so
if ($LASTEXITCODE) { throw 'Adapter link failed' }
```

## Patch contract

- `prepare.py` scans the downloaded ELF files. It does not write firmware.
- The 101-byte audio signature includes the unchanged virtual Flush call.
  The replacement uses relative branches within an 88-byte prefix. The address
  is discovered, not copied from the tested vehicle. The native helper embeds
  and independently verifies the same context and replacement.
- The timer patch changes one terminal JMP opcode to RET only after validating
  the callback, target, constructor/vtable links and matching PAUSED timer.
- `ram_patch.c` verifies process identity, start time, map/context and thread
  instruction pointers, stops threads for changes and uses private code pages.
  It does not write shared firmware pages. Its guardian retains the debug
  descriptors needed for restoration, including the covered partial-write and
  writer-exit cases tested by `--selftest` on the head unit.
- The helper self-test and live checks remain mandatory. Offline emulation is
  not a substitute for them or for an audible test on each new firmware.

Do not post the downloaded proprietary modules in this public repository.
For compatibility research, keep owner-provided dumps locally under `.local/`
and report hashes and redacted diagnostic findings instead of full binaries.
