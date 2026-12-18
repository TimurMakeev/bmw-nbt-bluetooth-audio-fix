# BMW NBT Bluetooth Audio Fix

[**Download for Windows and macOS (ZIP)**](https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix/archive/refs/heads/main.zip) · [Undo the patch](#undo-the-patch) · [Русская инструкция](GUIDE.ru.md)

This kit supports standard BMW NBT. NBT EVO, CIC and MGU are unsupported. The two components have independent compatibility checks.

Park before making changes. Keep ENET and power connected during each operation. Autostart files persist on NBT. Audio changes run in RAM.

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

## Connect ENET

You need a **BMW ENET cable (OBD-II to Ethernet)**. If your laptop has no Ethernet port, use a USB or USB-C Ethernet adapter. The iPhone connects to the car through Bluetooth.

1. Park, switch on the ignition and wait for iDrive to start.
2. Plug the wide end of the cable into the car’s OBD-II diagnostic socket, usually in the driver’s footwell. Connect the other end to the laptop’s Ethernet port or adapter.
3. Open **`start.cmd`** or **`start.command`** again. If the program is already waiting after an unsuccessful scan, press Enter to scan again.
4. Match the last seven VIN characters to your car if shown. For one car, press Enter. For several cars, type the correct row number and press Enter. Press `0` if unsure.

After you select the car, the program checks the head unit and opens SSH, a service connection to NBT, if necessary. Normally you do not need an IP address or password.

**On first connection**, compare the SSH fingerprint starting with `SHA256:` with a trusted record for this NBT or confirm it with the technician who configured the unit. Enter `1` only if it matches, or `0` to decline. Stop if the key has changed or you cannot verify it. The VIN alone cannot verify the key.

## Installation

Selecting a vehicle opens the menu. Choosing a number immediately runs the displayed action. Wait for the result before selecting another item.

1. **Поставить патч на звук** keeps voice messages and Reels audible while music is paused. The utility checks the files on this vehicle. If `PlayStateMonitor` is absent, it leaves the original timer alone. An unrecognized handler blocks installation.
2. **Поставить патч на микрофон** routes the primary phone’s voice channel to the iPhone. **Regular calls may also move to the handset**, including the other person’s voice. Keep only the audio patch if you want BMW hands-free calling. Two matching sets of phone modules are supported. An unknown set stops installation before any changes.

Choose either component or both in any order. Playback, a connected phone and a preliminary test are unnecessary.

## Autostart

The installer starts the service immediately. «Ожидание Bluetooth» means the service is waiting for the media module. The plugin starts the service again at boot. Plugin loading requires `A4A`, `REMOTE_HMI` and `A4A_REMOTE_APPS` set to `aktiv` in **HU_NBT → 3000 HMI**. The utility does not change coding.

Changing components backs up the previous package and may briefly interrupt both services. An unconfirmed rollback prevents another write.

### Removing the empty Bluetooth Audio item from Multimedia

Park and connect ENET. On macOS open `update-autostart.command`. On Windows run `.\start.cmd autostart update` from the program folder. Wait for the update to finish. The menu refreshes on the next full NBT startup. You do not need to install each patch again.

The plugin no longer requests a Multimedia row. It uses the `CarSharing` category. The [NBT integration notes](https://github.com/valinet/nbt-aacp/blob/main/docs/PARKING-RETURN.md) describe a separate row for this category on cars with factory car sharing enabled. The update leaves vehicle coding unchanged.

## Undo the patch

Choose «Откатить патч на звук» for audio or «Откатить патч на микрофон» for the microphone in the same menu slot. The other component stays enabled. Removing the last one disables shared autostart. Inactive files and backups remain on NBT. Press `0` to exit.

## Troubleshooting

- If no car appears, check NBT power and Ethernet, then retry.
- After a disconnection, reconnect and check both items. A lost connection does not automatically replay a write.
- If verification fails, retain the operation log in `.local`. Never remove the rollback lock manually.

## Terminal

Use `python nbt.py install audio`, `python nbt.py install mic`, `python nbt.py rollback audio` or `python nbt.py rollback mic` with a single vehicle on ENET. For multiple vehicles use the menu. Use `status` for diagnostics and `autostart disable` to disable both components. The command `rollback` without a component targets the legacy manual session.

[Validation and limits](VALIDATION.md) · [Build](DEVELOPMENT.md) · [License](../LICENSE)
