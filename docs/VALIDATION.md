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

## Public generalized build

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
