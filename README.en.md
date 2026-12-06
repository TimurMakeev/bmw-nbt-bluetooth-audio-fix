# BMW NBT Bluetooth Audio Fix

[Русский — руководство](README.md) · **English guide**

A reversible RAM patch for **original BMW NBT (QNX, x86)** to address silent
iPhone voice messages / short videos and the unwanted playback request about
10 seconds after a PAUSED notification. No SWFL flashing or replacement of
BMW media binaries is involved. Optional autostart installs this project's own
files in the writable HMI data directory.

## Connect to your car

Park, switch on NBT and connect ENET. From the program directory run
**`./start.command` on macOS** or **`.\start.cmd` in Windows PowerShell**.
To test the connection, reach the status screen and press **0** to exit.
Selection can open SSH. It does not install, upgrade or remove the patch.

1. Discovery shows the last seven VIN characters when available, gateway IP and
   wired adapter. Press Enter for a single car or enter the vehicle number.
   Until selection only discovery runs. Press 0 or q to cancel.
2. The program checks the head unit type and reads its own IP. EVO and unknown
   units are refused. An explicit refusal on TCP 22 triggers one activation
   attempt. An open port skips activation. A timeout or a broken network stops the
   attempt. The diagnostic acknowledgement alone does not establish SSH login.
3. On first use verify the fingerprint independently before typing `yes`.
   The program signs in as root and shows patch status automatically.
   The normal `pair` mechanism saves the key after login and QNX verification.
   A changed host key stops the connection before the password is read or sent.
4. The status screen offers a RAM test for a clean car. Confirm audible success
   before installing autostart. Manual sessions use the saved rollback plan.
   Disabling autostart verifies restoration and leaves the files inactive.
   An existing disabled package can be re-enabled by a backed-up V2 update.
   Confirm changes with `да` (Russian for yes). Exiting leaves a running patch active.
5. Enter refreshes status, S shows details, B returns to vehicle selection.
   After a normal restart wait for NBT to boot, then press R or launch again.
   Discovery, diagnostics and login run again. The tool never restarts NBT or
   repeats interrupted writes. Check status before deciding whether to retry.

The status screen distinguishes startup permission from current RAM activity.
It checks the process, lock, supervisor state and both application records in
the current log for evidence of activity and restoration. It cannot verify sound
or the actual instruction bytes. Leave unknown locks in place.

### Automatic login

Extract the complete archive, including `resources/`. No authorization server,
separate decryption key or files from another computer are needed. Initial Python
dependency installation requires internet access. Vehicle operations work offline.

Automatic root login on port 22 requires an identified original NBT and a
verified SSH host key. A custom user or port triggers a hidden password prompt.
A damaged bundle or failed login stops the operation. Replace a damaged download
with a clean copy instead of changing the integrity manifest.

**Security limitation.** Anyone who has the program can recover the activation
data and SSH password. Verify the host key, connect directly over ENET and
use the program only on your own car or with permission from the owner.

The new ENET integration still needs an actual vehicle test.

## Autostart V2 — one vehicle restart verified

On December 6, V2 automatically applied both patches after a diagnostic NBT
restart. The owner confirmed voice messages, Reels and responsive HMI before
and after that restart. Actual vehicle sleep remains untested. See the
[vehicle test record](docs/VEHICLE_TEST_2026-12-06.md) (Russian).

The original release was followed by reports of a frozen display and loss of
the patch after sleep. The actual freeze cause remains unconfirmed. V2 moves
launch work out of the HMI callback, supervises media process generations, and
refuses new writes during an unresolved rollback. Offline tests passed; actual
NBT sleep/wake testing is still required.

To upgrade an existing owned installation, connect ENET and select Bluetooth.

```bash
python bootstrap.py autostart update
```

On macOS, `./update-autostart.command` is equivalent. The updater backs up the
old package locally and on the unit, verifies rollback, replaces only project
files, and starts the new supervisor. **A normal NBT restart is required to load
the new HMI plugin.** The command does not restart the head unit. See the
[technical notes](docs/AUTOSTART_V2.md) (Russian).
In [two QNX emulator runs](docs/NBT_EMULATOR_RESULTS.md), HmiMain3D loaded
the plugin and its worker restarted the supervisor. The menu responded
throughout both tests. Vehicle sleep/wake validation remains open.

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
generalization is tested offline; the current helper also passed one vehicle
test and diagnostic reboot on `002.017.007`. See [validation and limitations](docs/VALIDATION.md).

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

- **Windows 10/11 or macOS**, Python **3.10+** (3.12 recommended) and ENET.
  On Windows use 64-bit x64 Python. Windows ARM can run x64 Python through
  emulation; native Windows ARM Python is not validated in this release.
- Original NBT. Automatic root login is included. The gateway supplies the head unit IP.
  Custom SSH ports must already be open.
- An iPhone paired to BMW by Bluetooth. Select Bluetooth and play ordinary music
  before testing so the media library is loaded. A phone-to-computer USB cable
  is not needed for the normal test.

System OpenSSH, Bash, WSL and QNX SDK are not needed to use the utility. Built QNX
helpers are included. Windows and macOS use the same Python SSH client, binary
transfers and verification logic.

## 1. Download and open the menu

Download the version containing `resources/` via **Code → Download ZIP** and extract the whole archive, or clone the repository.

```text
git clone https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix.git
cd bmw-nbt-bluetooth-audio-fix
```

**Windows:** run `start.cmd`, or open a terminal in the folder:

```text
py -3 bootstrap.py
```

**macOS:** run `start.command`, or use:

```bash
python3 bootstrap.py
```

Select a newer installed interpreter explicitly when needed, for example
`python3.12 bootstrap.py`. First launch creates `.venv`, installs dependencies and
verifies the package; subsequent launches open the Russian-language menu.
Internet is needed for initial setup, not for later vehicle operations.

Run `python bootstrap.py advanced` for the extended menu.

| Menu item | Action |
| --- | --- |
| 1 | Check Python, package integrity and local ENET interfaces without SSH login |
| 2 | Verify and save the head unit's SSH key |
| 3 | Check compatibility without applying the patch |
| 4 | Run the voice-message RAM test |
| 5 | Read status, process list and autostart logs |
| 6 | Roll back the temporary patch |
| 7–8 | Install or disable autostart |
| 9–10 | Download diagnostic logs or original media modules |
| 11 | Prepare an autostart package locally from a successful test |
| 12 | Upgrade the installed autostart package with a backup |
| 13 | Configure target address, port, user and local ENET source IP |

Selecting an action runs it. Autostart installation still requires a successful
test. Item 0 or closing the menu does not undo an active patch. The program
signs in automatically on each new connection.

All actions are also available as commands. Below, `python` means your Python
3.10+ command: typically `python3` on macOS or `py -3` on Windows. For example:

```text
python bootstrap.py doctor
python bootstrap.py scan
python bootstrap.py config --host auto --port 22
python bootstrap.py config --source-ip 169.254.10.20
python bootstrap.py config --source-ip auto
```

`169.254.10.20` is an example of the **computer's** ENET address, not the NBT
address. Use `--source-ip` to restrict discovery to one adapter. `--host` checks
the expected head unit IP against the diagnostic response. Set either to `auto`
to clear it. Settings are stored in `.local/config.json`. Help, `doctor`, `scan`,
`config` and `autostart prepare` never open SSH. The scan uses discovery only.

For command-line use, connect ENET while parked and register the key before
the first vehicle operation.

```bash
python bootstrap.py pair
```

Check the fingerprint shown by SSH before accepting it. The program
signs in automatically. Subsequent connections require
the saved key. A changed key is refused; do not blindly delete it to silence an error.

## 2. Check compatibility without patching media processes

Select Bluetooth on NBT and confirm that ordinary music is audible:

```bash
python bootstrap.py check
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
python bootstrap.py test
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

To omit the baseline, use `python bootstrap.py test --skip-baseline`. The 60-second
recordings are diagnostic windows, **not the patch lifetime**. The patch stays
active after the command finishes or the computer disconnects, until rollback,
media process exit or NBT restart. No autostart is installed by this command.

Successful application includes:

```text
APPLY NBTMediaMainApp bytes=1 OK
APPLY libNmeAvrcp.so bytes=88 OK
PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK
```

The menu and test prompts are in Russian. The numbered menu table, test steps
and English log markers above can be followed using this guide.

### Undo the temporary test

```bash
python bootstrap.py rollback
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
python bootstrap.py autostart install
```

Running this command means you have judged the audible test successful.
It checks the test records, helper checksum and current vehicle modules,
performs an isolated plugin linkage check, then installs its own package.
The `enabled` marker is created last. An existing installation is not overwritten.

The installer does not restart NBT. After a normal NBT restart,
select Bluetooth, play music and check:

```bash
python bootstrap.py status
```

For V2, look for `AUTOSTART_V2_ENTRY`, `WORKER_ALIVE`, `SELFTEST_OK`,
both `APPLY ... OK` lines and `PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK`, without a
later restore/failure. `WAITING_FOR_MEDIA` means the script is waiting for the
original media code to become available. Test a long voice message again.

After installation, the head unit starts the patch itself; the laptop and an
open SSH service are not required for subsequent startup. Applying the patch
may take a few seconds after Bluetooth becomes available. The boot script
checks the installed package and the exact vehicle files captured at install,
then waits for stable original instructions and process identities. A clean
rollback permits a new session. Failed attempts block the same generation;
unresolved rollback blocks every generation. A fresh PID/start time permits
rechecking after the prior guard has finished.

## 5. Disable autostart and undo the live patch

Reconnect ENET. Select Bluetooth so that the original code can
be checked, then run:

```bash
python bootstrap.py autostart disable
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

`autostart install` does not overwrite an existing installation. Use the explicit
`autostart update` command to upgrade or re-enable an owned package: it backs up
the previous files, verifies the original memory and installs the new version.

## Files, coding and troubleshooting

| Situation | What to check |
| --- | --- |
| SSH timeout; E-Sys sees the car | ENET must be available to the OS running the utility. For a VM, check adapter assignment/bridging and whether NBT SSH is open. |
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
