# BMW NBT Bluetooth Audio Fix

[Русский](README.md) · [Windows and macOS instructions](docs/GUIDE.en.md)

Two independent patches with automatic startup for standard **BMW NBT**. NBT EVO, CIC and MGU are unsupported.

| Menu item | Effect |
| --- | --- |
| **1. Поставить патч на звук** | Keeps Bluetooth audio available for voice messages and Reels while music is paused. Blocks automatic Play when a compatible timer is present. |
| **2. Поставить патч на микрофон** | Routes the primary phone’s voice channel to the iPhone. This also affects regular phone calls, including where you hear the call. |

While parked, connect ENET, open **`start.cmd`** on Windows or **`start.command`** on Mac and select your car. Verify the SSH key on first connection. Select an item and wait for the result. To install both, select each in either order.

**Rollback** replaces Install in the same slot. Removing one keeps the other enabled. Removing both turns off autostart.

No playback or manual test is required. The service waits for Bluetooth automatically. Startup after a reboot requires [plugin support in NBT](docs/GUIDE.en.md#autostart). The utility leaves FDL coding and firmware unchanged.
