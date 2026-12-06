# Current status: autostart V2, 2026-12-06

**V2 now passed one real NBT diagnostic reboot on `002.017.007`.** A vehicle-only
identity-output defect was fixed before successful application: private/anonymous
mapping diagnostics now go to stderr in `--identity` mode. The strict generation
comparison and native write/restore guards remain unchanged. The new regression
test failed before the fix and passed afterward; all 43 autostart tests passed.
The vehicle passed the loader, lock and native self-tests, both patches applied,
and the new HMI plugin automatically launched a single supervisor after reboot.
The owner confirmed voice messages, Reels and responsive HMI before and after
that restart. Deep sleep and long parking remain untested. See the
[vehicle record and remaining checks](VEHICLE_TEST_2026-12-06.md).

**All three isolated probes passed on QNX 6.5 SMP, `003_009_004`.** The
supervisor lock survived exec and was released on process death. Two vCPUs
let the unchanged RAM helper obtain a private page and verify restoration.
The one-vCPU control still correctly refused a shared page. The rebuilt loader
verified the same descriptor after both handles were closed using NOLOAD.
In two separate graphical QNX boots, HmiMain3D loaded the V2 plugin through
its factory. The same HMI worker launched the supervisor twice, 15 seconds
apart, after the test terminated the first lock owner. Down/Up changed the
selection before, during and after recovery. All nine frames per run matched
the unmodified menu. Both supervisors reached `WAITING_FOR_MEDIA`.
In a separate lifecycle test a guest-only adapter invoked the shipped factory
with BMW's dispatcher and bundles. Each HMI process completed two destroy and
recreate cycles before the adapter handed the last instance to BMW. A forced
HMI restart within the same QNX boot left one supervisor and one lock owner
with an unchanged PID across four process snapshots. The plugin logged a
single spawn in total and one worker heartbeat per HMI process. The host
reconnected the renderer and input devices between HMI processes. All six
menu frames matched the baseline.
In the separate `--manager` profile, the original BMW HMIControl service
handled two PluginUnload/PluginLoad cycles per boot in two fresh VMs with the shipped
manifest and library. No factory adapter was present. A separate read-only
process verified the instance was cleared and restored twice while the
library remained pinned. A repeated unload returned error 04 as expected.
The same HMI and supervisor stayed alive within each boot. The menu matched
all three baseline frames after the final reload in both runs.

The `--sleep` profile exercised three virtual display off/on cycles in one
QNX boot, each with a four-second QEMU pause retaining RAM. The guest reported
input disabled and ready again each time. Down/Up moved the selection to Radio
and back to Multimedia after every wake. The same lock owner handled one
synthetic media session per cycle and returned to waiting. Seven process
snapshots showed one HMI and one supervisor. This simulation does not exercise
hardware standby, ignition, real Bluetooth processes or audio.

Generation changes and incomplete rollback were exercised with simulated media only.
See the [guest results and reproduction commands](NBT_EMULATOR_RESULTS.md).

The historical vehicle test below covered one diagnostic reboot, not repeated
sleep/wake cycles. Subsequent use produced a frozen display and later loss of
the patch. The specific freeze cause remains unconfirmed. Do not interpret
that historical test as validation of continuous autostart reliability.

V2 is built for QNX 6.5 x86 and has offline lifecycle, lock ownership, generation,
rollback-blocking and upgrade transaction tests. The HMI host test deliberately
blocks spawn, destroys/recreates the app and closes the original DLL handle;
it verifies callbacks return and the sole worker remains in a pinned image.
BMW framework calls are mocked there; actual HMI/QNX behavior is not emulated.
The real QNX lock/exec and loader-pin probes run on the unit before an upgrade.
Native media writes retain the prior stop/write/restore algorithm and context
guards. New generation gates and read-only active-context checks do not certify
sleep/wake behavior. A real vehicle sleep/wake test is still required.

Final local verification on macOS: 42 autostart/lifecycle/upgrade tests and 38
portable/planner/SSH/x86-execution tests passed (80 total). The host lifecycle
test returned from creation/destruction while its mocked spawn was blocked.
QNX binaries were rebuilt, ELF dependencies and all libc imports were checked
against the saved vehicle libc; BMW framework imports remain unchanged.
The saved `002.017.007` modules produce exactly the installed replacement plan,
and the updater accepts the actual saved V1 package manifest. Fourteen native
context/stop/write/restore/guardian functions are unchanged from the baseline.
Bundle integrity, shell syntax, local manual links and offline bootstrap setup
passed. The local Windows autostart suite passed 10 tests and skipped 32.
Further vehicle validation, especially actual sleep/wake cycles, remains open.

See [the V2 operating notes](AUTOSTART_V2.md). The sections below document
previous versions and are not test results for V2.

# Validation record / Что проверено

## Vehicle evidence — original patch

On 2026-12-05, the original address-pinned implementation was tested on one
original BMW NBT B114, QNX 6.5 x86, SWFL `002.017.007`:

- The native write/execute/restore self-test passed.
- Both RAM modifications were applied; independent rollback checks passed.
- The owner confirmed audible complete voice messages past 10 seconds,
  repeated messages and Instagram Reels.
- After a subsequent NBT restart, the installed HMI plugin loaded and spawned
  the boot script, self-test and both patches without a manual patch launch.
  The owner confirmed that voice messages worked.
- On this unit all three persistent HMI FDL flags in the manuals were required.
  The boot script had to accept readable QNX named special files, while still
  checking their exact checksum/size.

This verifies a restart, not every possible long-sleep/power-loss cycle, phone
model, phone OS version, call/Siri interaction or firmware variant. Raw private
vehicle logs and identifiers are not published here.

## Historical public generalized build, before the V2 vehicle test

The public planner has no whole-file hash/version allowlist. It locates the
same reviewed instruction signatures and validates their links. The native
helper's fixed `0xe939` audio-address restriction was removed; its exact context,
replacement, process and memory checks remain.

The resulting helper has been rebuilt and tested offline, but **this new binary
has not yet been run on a vehicle**. The previously tested vehicle installation
has not been modified by preparing this repository. A fresh runtime self-test
and audible RAM test are required before installing this public build.

| Sample | Audio code VA | Timer patch VA | Interpretation |
| --- | --- | --- | --- |
| NBT `002.009.067` | `0xe939` | `0x082ac98d` | Both signatures accepted offline |
| NBT `002.017.007` | `0xe939` | `0x082ad183` | Both accepted; original implementation vehicle-tested |
| NBT `002.049.003` | `0xe9d9` | Not recognized | Audio signature accepted; full patch refused |
| NBT EVO `007.020.010` | Not supported | Not supported | Different platform; refused |

Addresses are analysis results, **not installation instructions**. Never reuse
them without the planner and live checks. A successful pattern match proves
the identified local code shape, not complete behavioral compatibility.

## Offline verification of this publication

- 16 planner, recovery and x86 execution tests passed.
- 24 isolated installation/boot/disable tests passed.
- The published build script compiled all five project payloads with the prepared
  QNX 6.5 x86 toolchain.
- Package checksums, ELF loader/dependencies, shell syntax and relative manual
  links were checked. The public file set was scanned for private paths, vehicle
  identifiers, SSH keys and credentials.

## Cross-platform terminal utility — 2026-12-05

[GitHub Actions run 47535698596](https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix/actions/runs/47535698596)
passed on Windows, macOS and Linux for the cross-platform host code:

- 38 portable/planner/recovery/SSH tests passed on each operating system.
- All 24 autostart contract/shell tests passed on macOS and Linux. Windows ran
  the 7 portable contract tests and intentionally skipped the 17 POSIX shell
  simulations; those scripts run on QNX in actual use.
- Fresh dependency installation, package integrity and native `start.cmd` /
  `start.command` launchers passed, including local network diagnostics.
- SSH integration tests used an ephemeral localhost server with legacy NBT
  algorithms, not an actual head unit. Binary transfers, large stderr, unknown
  and changed keys, command exit status and unacknowledged-request timeout were checked.

No native QNX payload changed for the terminal utility. Its new Python SSH
transport still needs a vehicle ENET test. CI does not establish audible behavior
or hardware-network behavior on either host OS.

## По-русски

На машине проверены исходный патч для `002.017.007`, откат и настоящий автозапуск
после перезапуска NBT. Владелец подтвердил звук голосовых и Reels, отсутствие
остановки голосового на 10-й секунде.

Для публичного выпуска убраны ограничения по хешам файлов и фиксированному
адресу аудиоблока. Полные проверки инструкций и памяти сохранены. Новая сборка
пересобрана и проверена без автомобиля; на машине её ещё нужно проверить.
Установленный ранее рабочий комплект владельца при подготовке репозитория не менялся.

Версии `002.009.067` и `002.017.007` распознаются полностью. В `002.049.003`
распознан аудиоблок, но не прежний таймер, поэтому полный патч отклоняется.
Поддержка всех прошивок NBT не заявляется. Отдельно проверяйте работу звука
на каждом новом сочетании прошивки и телефона.
