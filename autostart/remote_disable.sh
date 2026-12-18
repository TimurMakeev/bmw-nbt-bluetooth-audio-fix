#!/bin/sh
# Disable future launches FIRST, then request rollback and verify memory.
set -eu
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
D=/var/opt/hmi/data/rw/Plugins/NbtBtAudioPatch
R=/fs/ram3/nbt-bt-autostart
L=/var/opt/hmi/data/rw/.NbtBtAudioPatch-install.lock
HELPER=$1
FSUTIL=${HELPER%/*}/fs_util
case "$HELPER" in /fs/ram3/nbt-ram-auto-disable-*/ram_patch) ;; *) echo INVALID_HELPER; exit 2;; esac
test -f "$P/owner.txt" && test "$(cat "$P/owner.txt")" = NBT_BT_AUDIO_AUTOSTART_V1 || {
    echo PACKAGE_OWNERSHIP_NOT_CONFIRMED; exit 2;
}
mkdir "$L" || { echo INSTALL_OR_DISABLE_IN_PROGRESS; exit 2; }
trap '"$FSUTIL" rmdir "$L"' 0
rm -f "$P/enabled"
"$FSUTIL" sync
# Loaded plugin code also checks enabled. Removing the manifest prevents discovery.
M=$D/NbtBtAudioPatch.manifest
manifest_problem=0
if test -e "$M"; then
    if cmp -s "$P/plugin.manifest.original" "$M"; then
        if test -e "$M.disabled"; then
            if cmp -s "$M" "$M.disabled"; then rm "$M"; else manifest_problem=1; fi
        else mv "$M" "$M.disabled"; fi
    else echo FOREIGN_MANIFEST_LEFT_UNTOUCHED_AUTOSTART_DISABLED; manifest_problem=1; fi
fi
"$FSUTIL" sync
"$HELPER" --stop
n=0
supervisor_busy() {
    test -f "$P/autostart.version" || return 1
    "${HELPER%/*}/supervisor" --status
    status=$?
    # Unknown is busy, never proof that it is safe to proceed.
    test "$status" != 1
}
legacy_busy() { test ! -f "$P/autostart.version" && test -d /fs/ram3/nbt-bt-autostart.lock; }
client_busy() {
    test -f "$P/route_iphone" || return 1
    pidin arguments > "$R/disable-processes.log" || return 0
    if grep -F "$P/route_iphone iphone" "$R/disable-processes.log"; then return 0; else test "$?" != 1; fi
}
mkdir -p "$R"
while test -d /fs/ram3/nbt-ram-patch.lock || legacy_busy || supervisor_busy || client_busy; do
    test "$n" -lt 40 || { echo DISABLED_BUT_ROLLBACK_NOT_CONFIRMED; exit 4; }
    n=$((n+1)); sleep 1
done
mkdir -p "$R"
audio_checked=0
if test -f "$P/features" && test "$(cat "$P/features")" = mic; then
    test "$(cat "$P/plan.txt")" = NBT_RAM_PATCH_V2 || exit 5
elif "$HELPER" --check "$P/plan.txt" > "$R/disable-check.log" 2>&1; then
    audio_checked=1
else
    rc=$?
    # No writer/lock remains. Only a missing mapping with no prior apply
    # or positive guard rollback evidence may defer the live check.
    test "$rc" = 2 && grep -q 'expected one live mapping, found 0$' "$R/disable-check.log" &&
        grep -q '^PREFLIGHT_FAILED_NO_CHANGES$' "$R/disable-check.log" || { echo MEMORY_CHECK_FAILED; exit 5; }
    if test -s "$R/patch.log"; then
        grep -q '^ROLLBACK_CONFIRMED_BY_GUARD$' "$R/patch.log" || { echo ROLLBACK_UNCONFIRMED; exit 5; }
    fi
    echo AUDIO_NOT_LOADED
fi
test "$manifest_problem" = 0 || { echo MEMORY_RESTORED_FOREIGN_MANIFEST_NEEDS_REVIEW; exit 3; }
if test "$audio_checked" = 1; then echo DISABLED_AND_ORIGINAL_MEMORY_VERIFIED; else echo DISABLED_NO_AUDIO_SESSION; fi
