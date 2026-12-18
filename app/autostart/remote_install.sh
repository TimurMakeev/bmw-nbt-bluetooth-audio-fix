#!/bin/sh
# Transactional publication. Stage is RAM; both incoming dirs are OUTSIDE Plugins.
set -eu
umask 077
S=$1
case "$S" in /fs/ram3/nbt-ram-auto-install-*) ;; *) echo INVALID_STAGE; exit 2;; esac
BASE=/var/opt/hmi/data/rw
P=$BASE/NbtBtAudioPatch
D=$BASE/Plugins/NbtBtAudioPatch
A=$BASE/.NbtBtAudioPatch.runtime-incoming
B=$BASE/.NbtBtAudioPatch.plugin-incoming
L=$BASE/.NbtBtAudioPatch-install.lock
test -d "$BASE" || { echo PERSISTENT_ROOT_MISSING; exit 2; }
for path in "$P" "$D" "$A" "$B"; do
    test ! -e "$path" && test ! -L "$path" || { echo "PATH_ALREADY_EXISTS $path"; exit 2; }
done
test ! -d /fs/ram3/nbt-ram-patch.lock || { echo ACTIVE_PATCH_LOCK; exit 2; }
mkdir "$L" || { echo INSTALL_LOCK_PRESENT; exit 2; }
trap '"$S/runtime/fs_util" rmdir "$L"' 0
verify() {
    while read expected size relative; do
        case "$relative" in runtime/*|plugin/*) ;; *) return 1;; esac
        case "$relative" in *..*|*//*|*\\*) return 1;; esac
        actual=$(cksum < "$S/$relative") || return 1
        set -- $actual
        test "$#" -ge 2 && test "$1" = "$expected" && test "$2" = "$size" || return 1
    done < "$S/stage.cksum"
}
verify || { echo STAGE_CHECKSUM_FAILED; exit 3; }
mkdir "$A" "$B"
for f in owner.txt ram_patch fs_util supervisor autostart.version boot.sh plan.txt plan.json vehicle.cksum package.cksum plugin.manifest.original installation.json; do
    cp "$S/runtime/$f" "$A/$f"
    cmp -s "$S/runtime/$f" "$A/$f" || exit 3
done
for f in libNbtBtAudioPatch.so NbtBtAudioPatch.xml NbtBtAudioPatch_ALL_Texts.zip NbtBtAudioPatch_ALL_Images.zip NbtBtAudioPatch.manifest; do
    cp "$S/plugin/$f" "$B/$f"
    cmp -s "$S/plugin/$f" "$B/$f" || exit 3
done
# Legacy audio packages may have no component selector.
if test -f "$S/runtime/features"; then
    cp "$S/runtime/features" "$A/features"
    cmp -s "$S/runtime/features" "$A/features" || exit 3
    case "$(cat "$A/features")" in
        audio) test ! -f "$S/runtime/route_iphone" || exit 3;;
        mic|audio+mic) test -s "$S/runtime/route_iphone" && test -s "$S/runtime/route.cksum" || exit 3;;
        *) exit 3;;
    esac
fi
if test -f "$S/runtime/route_iphone" || test -f "$S/runtime/route.cksum"; then
    for f in route_iphone route.cksum; do
        cp "$S/runtime/$f" "$A/$f"
        cmp -s "$S/runtime/$f" "$A/$f" || exit 3
    done
    chmod 700 "$A/route_iphone"
fi
chmod 700 "$A" "$A/ram_patch" "$A/fs_util" "$A/supervisor" "$A/boot.sh"
chmod 755 "$B" "$B/libNbtBtAudioPatch.so"
chmod 644 "$B/NbtBtAudioPatch.xml" "$B/NbtBtAudioPatch.manifest" "$B/NbtBtAudioPatch_ALL_Texts.zip" "$B/NbtBtAudioPatch_ALL_Images.zip"
# No enabled marker exists until both complete directories are published.
mv "$A" "$P"
mkdir -p "$BASE/Plugins"
mv "$B" "$D"
echo 1 > "$P/enabled.tmp"
mv "$P/enabled.tmp" "$P/enabled"
"$P/fs_util" sync
echo INSTALLED_FOR_NEXT_HMI_START
