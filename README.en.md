# BMW NBT Bluetooth Audio Fix

Voice messages and Reels go silent when you pause music? Try this fix for **BMW NBT**. It does not support NBT EVO.

[**Download ZIP**](https://github.com/TimurMakeev/bmw-nbt-bluetooth-audio-fix/archive/refs/heads/main.zip) · [Русский](README.md)

You need a **BMW ENET** cable (OBD-II to Ethernet) and a Windows laptop or Mac. First launch requires internet access and [Python 3.10+](https://www.python.org/downloads/).

1. **Extract the entire ZIP.** With the car parked, switch on the ignition, connect your laptop to the car with the cable and play music over Bluetooth.
2. Open **`start.cmd`** on Windows or **`start.command`** on Mac.
3. Check your car’s VIN and press **Enter**. If asked to save a key, [verify it](docs/GUIDE.en.md#connect-enet) and press `1` and Enter.
4. Select **«Применить RAM-патч и проверить звук»** (apply the patch and test audio) with `1` and Enter. Press `1` and Enter again to confirm.
5. Follow the prompts and test a voice message longer than 30 seconds. Enter `1` if everything works or `0` if it doesn't, then press Enter.

## NBT coding for autostart

The manual test requires no coding. **Before installing autostart**, open **HU_NBT → 3000 HMI** and set `A4A`, `REMOTE_HMI` and `A4A_REMOTE_APPS` to `aktiv`. The program does not change these settings for you.

[Full guide](docs/GUIDE.en.md) · [Undo the patch](docs/GUIDE.en.md#undo-the-patch) · [Autostart](docs/GUIDE.en.md#enable-autostart) · [Troubleshooting](docs/GUIDE.en.md#troubleshooting)
