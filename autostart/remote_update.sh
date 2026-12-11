#!/bin/sh
# V1/V2 -> V2. Never writes in place to a loaded .so. Failed publication restores
# previous directories DISABLED; neither failed rollback nor stale media lock is ignored.
set -eu
umask 077
S=$1
case "$S" in /fs/ram3/nbt-ram-auto-update-*) ;; *) echo INVALID_STAGE; exit 2;; esac
ID=${S##*/}
case "$ID" in *[!a-zA-Z0-9_-]*) echo INVALID_ID; exit 2;; esac
BASE=/var/opt/hmi/data/rw
P=$BASE/NbtBtAudioPatch
D=$BASE/Plugins/NbtBtAudioPatch
A=$BASE/.NbtBtAudioPatch.runtime-incoming
B=$BASE/.NbtBtAudioPatch.plugin-incoming
L=$BASE/.NbtBtAudioPatch-install.lock
BACKUP=$BASE/.NbtBtAudioPatch-backup-$ID
R=/fs/ram3/nbt-bt-autostart
F=$S/runtime/fs_util
moved_p=0; moved_d=0; committed=0
for path in "$P" "$D"; do test -d "$path" && test ! -L "$path" || exit 2; done
test "$(cat "$P/owner.txt")" = NBT_BT_AUDIO_AUTOSTART_V1 || exit 2
cmp -s "$P/package.cksum" "$S/previous.cksum" || { echo PACKAGE_CHANGED_SINCE_BACKUP; exit 2; }
for path in "$A" "$B" "$BACKUP"; do
    test ! -e "$path" && test ! -L "$path" || { echo "PATH_ALREADY_EXISTS $path"; exit 2; }
done
mkdir "$L" || { echo INSTALL_LOCK_PRESENT; exit 2; }
cmp -s "$P/package.cksum" "$S/previous.cksum" || { "$F" rmdir "$L"; echo PACKAGE_CHANGED_AFTER_LOCK; exit 2; }
cleanup() {
    rc=$?
    trap - 0
    if test "$committed" = 0; then
        if test "$moved_p" = 1; then
            if test -d "$P"; then mv "$P" "$BACKUP/failed-runtime" || echo RECOVERY_RUNTIME_MOVE_FAILED; fi
            mv "$BACKUP/runtime" "$P" || echo RECOVERY_RUNTIME_RESTORE_FAILED
        fi
        if test "$moved_d" = 1; then
            if test -d "$D"; then mv "$D" "$BACKUP/failed-plugin" || echo RECOVERY_PLUGIN_MOVE_FAILED; fi
            mv "$BACKUP/plugin" "$D" || echo RECOVERY_PLUGIN_RESTORE_FAILED
        fi
        echo "UPDATE_INCOMPLETE_AUTOSTART_NOT_REENABLED backup=$BACKUP"
    fi
    "$F" rmdir "$L" || true
    exit "$rc"
}
trap cleanup 0
verify_stage() {
    while read expected size relative; do
        case "$relative" in runtime/*|plugin/*) ;; *) return 1;; esac
        case "$relative" in *..*|*//*|*\\*) return 1;; esac
        actual=$(cksum < "$S/$relative") || return 1
        set -- $actual
        test "$#" -ge 2 && test "$1" = "$expected" && test "$2" = "$size" || return 1
    done < "$S/stage.cksum"
}
verify_stage || { echo STAGE_CHECKSUM_FAILED; exit 3; }
mkdir "$A" "$B" "$BACKUP"
for f in owner.txt ram_patch fs_util supervisor autostart.version boot.sh plan.txt plan.json vehicle.cksum package.cksum plugin.manifest.original installation.json; do
    cp "$S/runtime/$f" "$A/$f"
    cmp -s "$S/runtime/$f" "$A/$f" || exit 3
done
for f in libNbtBtAudioPatch.so NbtBtAudioPatch.xml NbtBtAudioPatch_ALL_Texts.zip NbtBtAudioPatch_ALL_Images.zip NbtBtAudioPatch.manifest; do
    cp "$S/plugin/$f" "$B/$f"
    cmp -s "$S/plugin/$f" "$B/$f" || exit 3
done
chmod 700 "$A" "$A/ram_patch" "$A/fs_util" "$A/supervisor" "$A/boot.sh"
chmod 755 "$B" "$B/libNbtBtAudioPatch.so"
chmod 644 "$B/NbtBtAudioPatch.xml" "$B/NbtBtAudioPatch.manifest" "$B/NbtBtAudioPatch_ALL_Texts.zip" "$B/NbtBtAudioPatch_ALL_Images.zip"
# All uploads and incoming copies are complete before disabling the old package.
rm -f "$P/enabled"
M=$D/NbtBtAudioPatch.manifest
if test -e "$M"; then
    cmp -s "$M" "$P/plugin.manifest.original" || { echo FOREIGN_MANIFEST; exit 3; }
    if test -e "$M.disabled"; then cmp -s "$M" "$M.disabled" || exit 3; rm "$M";
    else mv "$M" "$M.disabled"; fi
fi
"$F" sync
"$S/runtime/ram_patch" --stop
mkdir -p "$R"
n=0
while :; do
    pidin arguments > "$R/update-processes.log" || exit 4
    busy=0
    if grep -F -e "$P/ram_patch" -e "$P/boot.sh" "$R/update-processes.log"; then busy=1;
    else status=$?; test "$status" = 1 || exit 4; fi
    if test ! -d /fs/ram3/nbt-ram-patch.lock && test "$busy" = 0; then break; fi
    test "$n" -lt 45 || { echo DISABLED_BUT_OLD_SESSION_NOT_FINISHED; exit 4; }
    n=$((n+1)); sleep 1
done
"$S/runtime/ram_patch" --check "$S/runtime/plan.txt" > "$R/update-original-check.log" 2>&1 || {
    echo DISABLED_BUT_ORIGINAL_MEMORY_NOT_CONFIRMED; exit 4;
}
# Old launcher directory is removable only after its processes ended and original
# bytes were checked. Never remove nbt-ram-patch.lock, even if it looks stale.
if test -d /fs/ram3/nbt-bt-autostart.lock; then "$F" rmdir /fs/ram3/nbt-bt-autostart.lock; fi
mv "$P" "$BACKUP/runtime"; moved_p=1
mv "$D" "$BACKUP/plugin"; moved_d=1
mv "$A" "$P"
mv "$B" "$D"
while read expected size path; do
    actual=$(cksum < "$path") || exit 5
    set -- $actual
    test "$1" = "$expected" && test "$2" = "$size" || exit 5
done < "$P/package.cksum"
# Old owner ended and originals were verified above. Archive its generation
# latches/logs so a new release is not mistaken for an old failed/active session.
for f in blocked.identity recovery.identity stable.identity state patch.log; do
    if test -f "$R/$f"; then mv "$R/$f" "$BACKUP/previous-$f"; fi
done
echo 1 > "$P/enabled.tmp"
mv "$P/enabled.tmp" "$P/enabled"
"$F" sync
committed=1
echo "UPDATED_V2_VERIFIED backup=$BACKUP"
