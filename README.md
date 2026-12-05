# BMW NBT Bluetooth Audio Fix

[Русский — руководство](README.ru.md) · **English guide**

A reversible RAM patch for **original BMW NBT (QNX, x86)** to address silent
iPhone voice messages / short videos and the unwanted playback request about
10 seconds after a PAUSED notification. No SWFL flashing or replacement of
BMW media binaries is involved. Optional autostart installs this project's own
files in the writable HMI data directory.

## Compatibility comes from the code, not a version number

There is **no firmware version or whole-file hash allowlist**. The planner reads
the two modules from your own NBT and looks for the reviewed instruction patterns.
It also verifies the timer name, its callback/vtable links, the 10,000 ms PAUSED
timer setup and the `RequestPlay` destination. The native helper independently
checks the actual process, original bytes and permitted replacement before writing.

This does **not** mean every NBT firmware is supported. If the code differs, is
missing or ambiguous, the full patch is refused. NBT EVO/ARM, CIC and MGU are
outside this project.

| Firmware sample | Audio pattern | Timer pattern | Evidence |
| --- | --- | --- | --- |
| Original NBT `002.009.067` | Found | Found | Offline analysis |
| Original NBT `002.017.007`, B114 | Found | Found | Original patch and autostart tested on one vehicle |
| Original NBT `002.049.003` | Found at a different address | Not found | Full patch refused; different timer logic needs investigation |

The public helper adds support for a relocated, identical audio block. That
generalization is tested offline; this newly built helper has not yet been
tested on a vehicle. See [validation and limitations](docs/VALIDATION.md).

## What changes

1. In `libNmeAvrcp.so`, PAUSED is treated locally as PLAYING with speed 1000,
   keeping the audio path active and skipping the associated flush. The raw
   device status is preserved; other states keep their original handling.
2. In `NBTMediaMainApp`, the recognized `PlayStateMonitor` callback returns
   instead of tail-calling `RequestPlay`. Other paths to `RequestPlay` remain.

The patch itself sends **no Play or Pause command** to the phone. It has no
120-second limit. A guardian requests/restores the original bytes on normal
rollback and covered failure paths. This is an experimental modification of
running media processes: test it while parked and keep the rollback command handy.

## Requirements

- macOS with Python **3.10+**, Git, OpenSSH and an ENET Ethernet connection.
  The host tools use macOS ENET interface detection. Native Windows execution
  is not provided; Linux has not been validated.
- Original NBT with **SSH already opened**, its root password, and a verified
  SSH host key. SSH unlocking, passwords and feature/license activation tools
  are not included.
- The head unit at `169.254.199.99:22`, the address used by the supplied transport.
  A different address requires a coordinated change to `run.py` and
  `enet_transport.py`; changing only the SSH target is insufficient.
- An iPhone paired to BMW by Bluetooth. Select Bluetooth and play ordinary
  music first so the media library is loaded. A USB connection to the phone is
  **not** needed for the normal test.

The compiled QNX helpers are included. Installing QNX SDP or compiling on the
head unit is not required for use.

## 1. Download and prepare the Mac

```bash
git clone https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix.git
cd bmw-nbt-bluetooth-audio-fix
./setup.sh
```

If your `python3` is older, select an installed newer version, for example
`PYTHON=python3.12 ./setup.sh`.


Setup creates `.venv`, installs the LZO decoder used to read the compressed
media executable, and checks the package. It does not connect to the car.

Connect ENET, switch the vehicle on while parked and open NBT SSH using your
existing method. Then register its SSH key:

```bash
./pair.command
```

Check the fingerprint shown by SSH before accepting it. Enter the NBT password
when SSH asks; it is not saved by these scripts. Subsequent connections require
the saved key. A changed key is refused; do not blindly delete it to silence an error.

## 2. Check compatibility without patching media processes

Select Bluetooth on NBT and confirm that ordinary music is audible:

```bash
./run.command --check-only
```

This downloads your own modules, builds a plan, uploads the helper into RAM,
runs a write/rollback self-test on an isolated child process and checks the
live media code. It makes no patch to media processes and installs no autostart.

If a pattern is missing, a checksum differs or a self-test fails, stop and inspect
the local logs. Do not remove the checks or force offsets from another firmware.
An already active patch makes the original-byte preflight fail; use autostart
status instead of starting another copy.

## 3. Run the temporary RAM test

```bash
./run.command
```

Follow the terminal prompts:

1. Prepare a voice message longer than 30 seconds. Press Enter to record a
   60-second baseline, then play the message.
2. Rewind and pause it. Press Enter to apply the two-part patch.
3. Switch **radio → Bluetooth**. Press Enter to start the second recording,
   then play the same message.
4. Check that the entire message is audible, that it passes 10 seconds, and
   that a second message, Reels and normal music work. Type your observation
   when prompted; it is saved locally.

To omit the baseline, use `./run.command --skip-baseline`. The 60-second
recordings are diagnostic windows, **not the patch lifetime**. The patch stays
active after the command finishes or the Mac disconnects, until rollback,
media process exit or NBT restart. No autostart is installed by this command.

Successful application includes:

```text
APPLY NBTMediaMainApp bytes=1 OK
APPLY libNmeAvrcp.so bytes=88 OK
PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK
```

Some inherited diagnostics are in Russian; the interactive test prompts and
the log markers above can be followed using this guide.

### Undo the temporary test

```bash
./rollback.command
```

The command requests a stop and independently verifies the original bytes.
Keep the `.local` directory: it contains the recovery plan. After rollback,
switch radio → Bluetooth again. Closing Terminal does **not** roll back a
started patch. If autostart was installed, use the disable command below instead.

## 4. Install autostart only after a successful audible test

For the HMI plugin to load, use your coding tool to set these FDL parameters
under **HU_NBT → 3000 HMI** to `aktiv`:

```text
A4A               = aktiv
REMOTE_HMI        = aktiv
A4A_REMOTE_APPS   = aktiv
```

Use actual persistent FDL coding. Cached `sysetshell setc/store` changes did not
survive restart on the tested unit. The installer does not perform coding.

From the same local checkout that contains the successful test:

```bash
./install-autostart.command
```

Running this command means you have judged the audible test successful.
It checks the test records, helper checksum and current vehicle modules,
performs an isolated plugin linkage check, then installs its own package.
The `enabled` marker is created last. An existing installation is not overwritten.

The installer does not restart NBT. After a normal NBT restart, reopen SSH,
select Bluetooth, play music and check:

```bash
./status-autostart.command
```

Look for `FACTORY_ENTER`, `BASE_CONSTRUCTED`, `BOOT_SPAWNED`, `SELFTEST_OK`,
both `APPLY ... OK` lines and `PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK`, without a
later restore/failure. `WAITING_FOR_MEDIA` means the script is waiting for the
original media code to become available. Test a long voice message again.

After installation, the head unit starts the patch itself; the laptop and an
open SSH service are not required for subsequent startup. Applying the patch
may take a few seconds after Bluetooth becomes available. The boot script
checks the installed package and the exact vehicle files captured at install,
then performs at most one apply attempt per NBT boot. It does not automatically
reapply after a media process crash within the same boot.

## 5. Disable autostart and undo the live patch

Reconnect ENET and open SSH. Select Bluetooth so that the original code can
be checked, then run:

```bash
./disable-autostart.command
```

Success is reported as:

```text
DISABLED_AND_ORIGINAL_MEMORY_VERIFIED
```

It removes the enable marker, disables the plugin manifest, requests rollback
and verifies the original memory. Inert package files are retained for diagnosis;
the three FDL settings are not changed. `DISABLED_BUT_MEMORY_CHECK_FAILED` means
future startup was disabled but the current memory check was not confirmed —
do not describe that result as a fully verified rollback.

There is no automatic update/re-enable command in this release. A retained
installation is deliberately not overwritten by `install-autostart.command`.

## Files, coding and troubleshooting

| Situation | What to check |
| --- | --- |
| SSH timeout; E-Sys sees the car | Ethernet must be available to macOS, not exclusively attached to a Windows VM. Check ENET and whether SSH is open. |
| Missing media module | Select Bluetooth and play normal music before running the preflight. |
| Pattern not found / ambiguous | This firmware's code is not recognized. No full patch is applied. |
| `PACKAGE_REFUSED` / `FIRMWARE_REFUSED` | Installed files or vehicle firmware differ from the captured package. Investigate; do not bypass the guard. |
| Works manually, not after restart | Check the three persistent FDL settings and the plugin/boot logs. |
| After FDL/VO coding | Package files may remain, but coding can reset the three settings and prevent plugin loading. Check them again. |
| After a firmware update | The old installation is expected to refuse changed modules. A fresh compatibility analysis and test are required. |

Vehicle downloads, host keys and test logs stay under ignored `.local/`.
Do not post that whole folder in a public issue. Share only relevant, redacted
log excerpts. Persistent on-unit paths are:

```text
/var/opt/hmi/data/rw/NbtBtAudioPatch
/var/opt/hmi/data/rw/Plugins/NbtBtAudioPatch
```

Runtime logs are in `/fs/ram3/nbt-bt-plugin.log` and
`/fs/ram3/nbt-bt-autostart/`. These are RAM files and disappear after a full reboot.
The normal test does not capture Bluetooth HCI packets. Optional
`--capture-iphone` requires a separately configured `pymobiledevice3` environment
and iPhone logging setup; neither is needed for use.

Developer build and test instructions: [DEVELOPMENT.md](docs/DEVELOPMENT.md).
Attribution and noncommercial licensing: [NOTICE.md](NOTICE.md), [LICENSE](LICENSE).
