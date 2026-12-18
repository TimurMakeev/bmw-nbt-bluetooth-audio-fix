#!/bin/bash
# Developer-only build with an already installed QNX 6.5 x86 toolchain.
# No SDK, system libraries or firmware are downloaded by this script.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cc="${NBT_CC:-i486-pc-nto-qnx6.5.0-gcc}"
cxx="${NBT_CXX:-i486-pc-nto-qnx6.5.0-g++}"
: "${NBT_QNX_INCLUDE:?Set NBT_QNX_INCLUDE to the QNX 6.5 headers directory}"
: "${NBT_QNX_LIBDIR:?Set NBT_QNX_LIBDIR to the QNX 6.5 x86 link-library directory}"
stage="$here/build"
app="$here/../app"
mkdir -p "$stage"
"$cc" -O0 -Wall -Wextra -Werror -I"$NBT_QNX_INCLUDE" "$app/ram_patch.c" -L"$NBT_QNX_LIBDIR" -o "$stage/ram_patch.experimental"
"$cc" -O0 -Wall -Wextra -Werror -I"$NBT_QNX_INCLUDE" "$app/status_trace.c" -L"$NBT_QNX_LIBDIR" -o "$stage/status_trace.experimental"
cat > "$stage/app-link-only.c" <<'C'
/* Link-time symbol placeholders only: NEVER INSTALL THIS LIBRARY ON NBT. */
void _ZN3bmw11BasicStringIcEC1EPKc(void) {__builtin_trap();}
void _ZN3bmw11BasicStringIcED1Ev(void) {__builtin_trap();}
void _ZN3bmw9PluginAppC1ERNS_11IDispatcherENS_11BasicStringIcEERKNS_6BundleES7_(void) {__builtin_trap();}
void _ZN3bmw9PluginAppD1Ev(void) {__builtin_trap();}
C
echo '{ global: pluginAppInfo; local: *; };' > "$stage/exports.map"
"$cc" -shared -fPIC -nostdlib -Wl,-soname,libAppFramework.A.so "$stage/app-link-only.c" -o "$stage/libAppFramework.A.so"
"$cxx" -O2 -Wall -Wextra -Werror -D_QNX_SOURCE -I"$NBT_QNX_INCLUDE" -shared -fPIC -fno-exceptions -fno-rtti -nodefaultlibs -Wl,-z,defs -Wl,--version-script,"$stage/exports.map" "$app/autostart/boot_plugin.cpp" -L"$stage" -lAppFramework.A -L"$NBT_QNX_LIBDIR" -lc -lgcc -o "$stage/libNbtBtAudioPatch.so"
for name in loader_check fs_util supervisor; do
    "$cc" -O2 -Wall -Wextra -Werror -I"$NBT_QNX_INCLUDE" "$app/autostart/$name.c" -L"$NBT_QNX_LIBDIR" -o "$stage/$name"
done
"$cc" -O2 -Wall -Wextra -Werror -fno-strict-aliasing -Wl,-z,noexecstack -DTRIAL -DSESSION -I"$NBT_QNX_INCLUDE" "$app/autostart/route_iphone.c" -L"$NBT_QNX_LIBDIR" -o "$stage/route_iphone"
echo 'Built into dev/build/. Review/test before replacing the shipped payload and resealing.'
