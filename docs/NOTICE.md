# Attribution and distribution

Required Notice: Copyright (c) 2026 Timur Makeev and contributors

The host tools and RAM patch logic are distributed under the PolyForm
Noncommercial License 1.0.0 in [LICENSE](../LICENSE).

The HMI plugin ABI declarations were adapted from
[mbalous/nbt-android-auto](https://github.com/mbalous/nbt-android-auto).
The plugin's spawn-based launcher, RAM patch, guardian and installation logic
are specific to this project. Upstream required notices are retained:

Required Notice: Copyright (c) 2026 the NBT Android Auto contributors

Required Notice: Copyright (c) 2026 nanaisu - NBT-AAD (https://github.com/Sq00ky/Supra-iDrive6-Android-Auto)

This repository includes the project's own QNX executables and a small set of
instruction signatures needed to identify the patch sites. It does not include
complete BMW firmware images, BMW/Cinemo/QNX runtime libraries, SDK headers,
vehicle dumps or license activators. The portable build contains reversible
ENET activation and SSH login records. Anyone with a copy can recover those
credentials. Only use it on a vehicle you own or have permission to service.
The executables dynamically use libraries already present on the head unit.

lzokay, Paramiko, cryptography and Unicorn are separately installed development/runtime dependencies;
their upstream licenses apply. They are not vendored here.

BMW and iDrive are trademarks of BMW AG. QNX and other product names belong to
their respective owners. This project is independent and is not endorsed by
BMW, Harman, Cinemo, Apple or QNX.

The Bluephone microphone client in app/autostart/route_iphone.c adapts the
DSI client from nbt-android-auto. It uses a C adapter for the primary phone
and requests handset routing for an eligible voice session. The required
notices above and the project license apply to this component as well.
