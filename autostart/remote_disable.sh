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
while test -d /fs/ram3/nbt-ram-patch.lock || legacy_busy || supervisor_busy; do
    test "$n" -lt 40 || { echo DISABLED_BUT_ROLLBACK_NOT_CONFIRMED; exit 4; }
    n=$((n+1)); sleep 1
done
mkdir -p "$R"
"$HELPER" --check "$P/plan.txt" > "$R/disable-check.log" 2>&1 || {
    cat "$R/disable-check.log"; echo DISABLED_BUT_MEMORY_CHECK_FAILED; exit 5;
}
test "$manifest_problem" = 0 || { echo MEMORY_RESTORED_FOREIGN_MANIFEST_NEEDS_REVIEW; exit 3; }
echo DISABLED_AND_ORIGINAL_MEMORY_VERIFIED
