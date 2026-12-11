# BMW NBT Bluetooth Audio Fix

[**Download for Windows and macOS (ZIP)**](https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix/archive/refs/heads/main.zip) · [Undo the patch](#undo-the-patch) · [Русская инструкция](GUIDE.ru.md)

If Bluetooth music from your iPhone works but voice messages and Reels go silent when you pause the music, this patch may help. It keeps the audio channel open and stops NBT from requesting playback again roughly 10 seconds after a pause.

**For original BMW NBT only.** NBT EVO, CIC and MGU are unsupported. If you are unsure which system you have, the program checks the head unit after you select your car. Compatibility also depends on the firmware.

| What do you want to do? | Start here |
| --- | --- |
| Try it on your car | [Download the program](#download-and-launch) and [test the patch](#apply-the-patch-and-test-the-sound) |
| Have it start after NBT restarts | After a successful test, [enable autostart](#enable-autostart) |
| Restore normal operation | [Undo the patch](#undo-the-patch) using the option shown for your car |

> [!IMPORTANT]
> Work while parked. Keep NBT powered on and the cable connected during installation and rollback. This experimental patch changes running software in memory without reflashing NBT. Optional autostart also saves files on the head unit.

## Download and launch

**At home, with internet access**

1. Install Python 3.10 or newer if needed. Get [Python for Windows, 64-bit](https://www.python.org/downloads/windows/) or [Python for macOS](https://www.python.org/downloads/macos/).
2. [Download the ZIP](https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix/archive/refs/heads/main.zip) or choose **Code → Download ZIP** on the repository page.
3. **Extract the entire ZIP.** On Windows, right-click it and choose **Extract All**. On a Mac, double-click it. Open `bmw-nbt-bluetooth-audio-fix-main`. Keep all the files together, including `resources`.
4. Double-click the launcher for your computer.

| System | File to open | Terminal alternative from the extracted folder |
| --- | --- | --- |
| Windows 10/11 | **`start.cmd`** | `.\start.cmd` in PowerShell |
| macOS | **`start.command`** | `bash start.command` in Terminal |

The first launch installs dependencies from the Alibaba Cloud PyPI mirror (`mirrors.aliyun.com`). If you see **«Автомобили не найдены»** (no cars found) at home, setup is complete. Press `0` and Enter. You can work offline in the car.

**Keep this folder.** The hidden `.local` folder holds your test results and rollback plan. Keep using the same copy. Do not rename or move it before rollback.

## Connect ENET

You need a **BMW ENET cable (OBD-II to Ethernet)**. If your laptop has no Ethernet port, use a USB or USB-C Ethernet adapter. The iPhone connects to the car through Bluetooth.

1. Park, switch on the ignition and wait for iDrive to start.
2. Plug the wide end of the cable into the car’s OBD-II diagnostic socket, usually in the driver’s footwell. Connect the other end to the laptop’s Ethernet port or adapter.
3. Select **Bluetooth audio** in iDrive. Play music from your iPhone and confirm you can hear it through the car speakers.
4. Open **`start.cmd`** or **`start.command`** again. If the program is already waiting after an unsuccessful scan, press Enter to scan again.
5. Match the last seven VIN characters to your car if shown. For one car, press Enter. For several cars, type the correct row number and press Enter. Press `0` if unsure.

After you select the car, the program checks the head unit and opens SSH, a service connection to NBT, if necessary. Normally you do not need an IP address or password.

**On first connection**, compare the SSH fingerprint starting with `SHA256:` with a trusted record for this NBT or confirm it with the technician who configured the unit. Enter `1` only if it matches, or `0` to decline. Stop if the key has changed or you cannot verify it. The VIN alone cannot verify the key.

The menu is in Russian. **Selecting the car does not apply the patch.** Press `0` to exit. To perform an action, enter its number and press Enter. At a confirmation prompt, type **`1` for yes** or **`0` for no** and press Enter. Match the labels below because the numbers change with the car’s status.

## Apply the patch and test the sound

No BMW coding is needed for the first test. Have a voice message **longer than 30 seconds** ready.

1. Choose **«Применить RAM-патч и проверить звук»** (apply the temporary patch and test audio) and confirm. If the app cannot find `PlayStateMonitor` but recognizes the audio module, it offers an audio-only test. Enter `1` to continue or `0` to cancel. This mode leaves the playback timer unchanged and does not support autostart.
2. **Before the patch**, press Enter when prompted, play the message and wait for the first 60-second check to finish.
3. Rewind the message and pause it. Press Enter when prompted to apply the patch. Wait for **«ПАТЧ АКТИВЕН БЕЗ ОГРАНИЧЕНИЯ ВРЕМЕНИ»** (patch active with no time limit).
4. **After the patch**, switch iDrive to radio and back to Bluetooth. When prompted, press Enter and play the same message again. Wait for the second check to finish.
5. Listen past 10 seconds and through to the end. Try another message, Reels and music. Check that the screen responds. At the final prompt, type `1` if everything works or `0` if anything failed and press Enter. A `0` prevents autostart installation from this test and leaves the manual patch active.

Each check records Bluetooth diagnostics for 60 seconds. The patch remains active after closing the window or disconnecting the laptop until rollback, media process exit or an NBT restart.

If audio still fails or the screen becomes less responsive, [roll back the manual patch](#undo-the-patch). Leave autostart off.

## Enable autostart

Use this optional step only after a successful sound test if you want NBT to apply the patch after a restart.

1. Choose **«Откатить ручной патч и проверить память»** (roll back the manual patch and verify memory). Wait for **«ОТКАТ ПОДТВЕРЖДЁН»** (rollback verified). This preserves the test results and makes the install option available.
2. Check that all three settings below are permanently enabled under **HU_NBT → 3000 HMI**. This is a separate BMW configuration step called FDL coding. **The program does not change these settings.** If you are unfamiliar with BMW coding, show this list to a specialist and keep a record of the original values.

   | Setting | Value |
   | --- | --- |
   | `A4A` | `aktiv` |
   | `REMOTE_HMI` | `aktiv` |
   | `A4A_REMOTE_APPS` | `aktiv` |

3. Use the same program folder and the same car. Choose **«Установить автозапуск после успешного теста звука»** (install autostart after a successful audio test) and confirm. Wait for **«УСТАНОВЛЕНО»** (installed).
4. The program does not restart NBT. After the next normal restart, select Bluetooth, play music and wait a few seconds. Try the voice message without manually starting the patch.
5. Reopen the program or press `R` in the vehicle menu to reconnect. Look for **«Автозапуск включён. Обе части RAM-патча активны.»** (autostart enabled, both parts active). If activity is still unconfirmed, press Enter a little later. Press `S` for details.

You can leave the laptop and cable at home for future starts. To re-enable a disabled installation, choose **«Включить патч через обновление V2 с резервной копией»** (update to V2 with a backup).

## Undo the patch

[Reconnect ENET](#connect-enet), select Bluetooth, play music and open the program. Choose your vehicle, select the appropriate action below and press `1` and Enter to confirm or `0` and Enter to cancel.

| Current state | Menu action | Confirmation |
| --- | --- | --- |
| Manual patch or saved manual session | **Откатить ручной патч и проверить память** | `ОТКАТ ПОДТВЕРЖДЁН` |
| Autostart enabled | **Отключить автозапуск и откатить патч** | `DISABLED_AND_ORIGINAL_MEMORY_VERIFIED` |
| Installed but already disabled | No further action if rollback was verified | Do not select re-enable |

After confirmation, switch from radio back to Bluetooth. Disabling autostart restores normal operation and prevents future application. Inactive files remain on NBT. The three FDL settings stay unchanged.

> [!WARNING]
> Closing the window, deleting the program from the laptop or removing the cable does not undo the patch. If the connection drops or you see `DISABLED_BUT_MEMORY_CHECK_FAILED`, memory restoration is unconfirmed. Reconnect, press `S` and keep the log. Do not start another test or manually remove locks.

## Troubleshooting

| Problem | What to try |
| --- | --- |
| Window closes immediately | Run the command from the launch table in a terminal in the extracted folder. Check your Python version and internet connection for setup. |
| No cars found | Wait for iDrive, check both cable ends and the adapter. Allow local network access when prompted. Press Enter to rescan. |
| Missing media module or `WAITING_FOR_MEDIA` | Select Bluetooth audio, play music and press Enter to refresh status. |
| No autostart install option | Check that you are in the original folder, confirmed a successful sound test with `1` and completed manual rollback. |
| Compatibility or integrity check failed | Stop. Keep all checks enabled. If the download is damaged, extract a fresh copy separately and retain the original folder for rollback. |
| Patch did not start after a restart | Press `S` and check the three FDL settings. Vehicle coding may reset them. |

Keep `.local` private. It contains files from the car and connection details. Remove VINs, IP addresses and personal information before sharing log excerpts.

## What has been tested

On one NBT running `002.017.007` the owner confirmed audio and screen response after [one diagnostic restart](VEHICLE_TEST_2026-12-06.md). On December 11, automatic SSH activation and [recovery after a guardian-confirmed rollback](VEHICLE_TEST_2026-12-11.md) were tested on the same car. A display freeze previously occurred after extended parking. **Real vehicle sleep with the updated supervisor is still untested.**

Anyone with a copy of this program can recover the activation data and SSH password. Connect ENET directly and use the program only on a vehicle you own or have permission to service.

<details>
<summary><strong>Advanced reference · commands, firmware and logs</strong></summary>

Run commands from the program folder. Prefix each with `.\start.cmd` on Windows or `bash start.command` on macOS. For example, use `.\start.cmd doctor` or `bash start.command doctor` to check the computer. For first-time command-line access, run `pair` and verify the fingerprint before other vehicle operations.

| Launcher argument | Action |
| --- | --- |
| `doctor` / `scan` | Check the computer / find vehicles without opening SSH |
| `advanced` / `config` | Open the extended menu / show connection settings |
| `pair` | Verify and save the NBT host key |
| `check` | Check compatibility without modifying media processes |
| `test` / `rollback` | Run the sound test / undo the manual patch |
| `status` / `logs` | Show status / save logs |
| `autostart install` | Install autostart after a successful test |
| `autostart disable` | Disable autostart, roll back the patch and verify memory |
| `autostart update` | Back up and upgrade or re-enable an existing installation |
| `download` / `autostart prepare` | Download original media modules / prepare the package locally |

To restrict discovery to one adapter, pass its local IP to `config --source-ip`. Use `config --source-ip auto` to clear the restriction. The `--host` option checks the expected head unit IP. The gateway has its own address.

The program checks two modules from your NBT and verifies the running code before writing. It keeps the audio channel active during pause in `libNmeAvrcp.so` and blocks the pause timer’s call to `RequestPlay` in `NBTMediaMainApp`. The patch itself sends no Play or Pause command to the iPhone.

| Original NBT firmware | Evidence |
| --- | --- |
| `002.009.067` | Both patterns found during offline analysis |
| `002.017.007`, B114 | Patch and autostart tested on one car |
| `002.049.003` | Only the audio pattern was found. Full patch refused |

V2 logs in `/fs/ram3/nbt-bt-autostart/` disappear on a full restart. Use `logs` to save them before restarting. For `PACKAGE_REFUSED` or `FIRMWARE_REFUSED`, check for changes to installed files or firmware. A firmware update requires a new compatibility check.

After an abnormal exit of an active patch, each session's private pipe carries an applied acknowledgement from the writer and a rollback acknowledgement from its guardian. Recovery requires both acknowledgements, EOF, writer termination, no old helper or lock, and fresh checks of original instructions. There is no fixed recovery delay after that event. Native selftests, generation checks and stopped-target write guards remain mandatory. Cold startup still uses the stability window; unavailable media is retried every 3 seconds. Unfinished rollback, malformed/missing events, failed application and failed selftest remain blocked. This event-driven build has passed local tests but is not yet installed or timed on a car; the recorded 16.9-second result belongs to the previous build.

[Autostart V2 and upgrades](AUTOSTART_V2.md) · [Validation and limits](VALIDATION.md) · [QNX emulator](NBT_EMULATOR_RESULTS.md) · [Build and tests](DEVELOPMENT.md)

</details>

[Credits](../NOTICE.md) · [Noncommercial license](../LICENSE)
