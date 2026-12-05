#!/bin/sh
# Loaded by our HMI plugin. Wait only for readiness; no patch lifetime limit.
PATH=/bin:/usr/bin:/sbin:/usr/sbin:/opt/sys/bin
export PATH
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
R=/fs/ram3/nbt-bt-autostart
L=/fs/ram3/nbt-bt-autostart.lock
umask 077
test -f "$P/enabled" || exit 0
mkdir "$L" 2>/dev/null || exit 0
mkdir -p "$R" || { "$P/fs_util" rmdir "$L"; exit 1; }
exec >> "$R/boot.log" 2>&1
cleanup() { "$P/fs_util" rmdir "$L" 2>/dev/null; }
trap cleanup 0
trap 'test ! -x "$P/ram_patch" || "$P/ram_patch" --stop; exit 1' 1 2 15
echo 'AUTOSTART_ENTRY'
test -f "$P/enabled" || exit 0
# A failed apply is not retried on every HMI reload in the same NBT boot.
test ! -f "$R/attempted" || { echo 'ALREADY_ATTEMPTED_THIS_BOOT'; exit 0; }
verify() {
    while read expected size path; do
        test -n "$path" || return 1
        # QNX's compressed-executable loader exposes NBTMediaMainApp as a
        # readable named special file, not S_IFREG. Still require an exact
        # checksum/size; directories and unreadable/missing paths are refused.
        test -r "$path" && test ! -d "$path" || { echo "UNREADABLE_PAYLOAD $path"; return 1; }
        actual=$(cksum < "$path") || return 1
        # QNX pads columns and adds STDIN; compare the two numeric fields.
        set -- $actual
        test "$#" -ge 2 && test "$1" = "$expected" && test "$2" = "$size" || { echo "CHECKSUM_MISMATCH $path"; return 1; }
    done < "$1"
}
verify "$P/package.cksum" || { echo 'PACKAGE_REFUSED'; exit 1; }
verify "$P/vehicle.cksum" || { echo 'FIRMWARE_REFUSED'; exit 1; }
# Bluetooth can be selected long after boot. Keep waiting in RAM until it is
# ready or the owner disables the package; never expire after three minutes.
echo 'WAITING_FOR_MEDIA'
while :; do
    test -f "$P/enabled" || { echo 'DISABLED_WHILE_WAITING'; exit 0; }
    if "$P/ram_patch" --check "$P/plan.txt" > "$R/check.log" 2>&1; then break; fi
    sleep 3
done
test -f "$P/enabled" || exit 0
"$P/ram_patch" --selftest > "$R/selftest.log" 2>&1 || { echo 'SELFTEST_REFUSED'; exit 1; }
test -f "$P/enabled" || exit 0
: > "$R/attempted"
# Native helper independently checks enabled before each patch and while running.
"$P/ram_patch" --apply-enabled "$P/plan.txt" > "$R/patch.log" 2>&1
result=$?
echo "AUTOSTART_FINISHED result=$result"
exit "$result"
