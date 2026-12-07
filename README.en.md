# BMW NBT Bluetooth Audio Fix

[**Download ZIP for Windows and macOS**](https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix/archive/refs/heads/main.zip) · [Русский](README.md)

For voice messages and Reels over Bluetooth on **BMW NBT**. NBT EVO is unsupported.

## Enable autostart

You need a laptop and a **BMW ENET** cable (OBD-II to Ethernet). First launch requires internet access and [Python 3.10+](https://www.python.org/downloads/).

1. **Code the NBT.** Under **HU_NBT → 3000 HMI**, set `A4A`, `REMOTE_HMI` and `A4A_REMOTE_APPS` to `aktiv`. The program does not do this for you.
2. Park the car, switch on the ignition, connect the laptop with the cable and play music over Bluetooth.
3. **Extract the entire ZIP.** Open `start.cmd` on Windows or `start.command` on Mac. Check the VIN and press Enter. On first connection, [verify the key](docs/GUIDE.en.md#connect-enet).
4. Select **«Установить автозапуск после успешного теста звука»** (install autostart). Confirm with `1` and Enter. Wait for **«УСТАНОВЛЕНО»** (installed). The patch starts the next time NBT boots.

**Missing the install option?** Choose «Применить RAM-патч и проверить звук» (test audio). If audio works, confirm the result and choose «Откатить ручной патч и проверить память» (roll back the manual patch). The install option appears after rollback. Audio-only mode does not support autostart.

**Undo the patch.** Reconnect, select **«Отключить автозапуск и откатить патч»** (disable autostart and roll back) and confirm. Keep the cable connected until the operation finishes.

[Full guide](docs/GUIDE.en.md) · [Troubleshooting](docs/GUIDE.en.md#troubleshooting)
