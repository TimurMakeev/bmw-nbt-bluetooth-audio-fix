#!/boot/bin/sh
# Diskless guest only. Exercise the actual observer against synthetic identities.
test "$0" = /probe/nap.sh && test "$1" = watch || exit 2
export PATH=/boot/bin
trap 'echo HMI_PROBE_DONE $?' EXIT
R=/fs/ram3/nbt-bt-autostart
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
L=/fs/ram3/nbt-ram-patch.lock
hmi=$2

await_state() {
    n=0
    while test "$n" -lt 60; do
        kill -0 "$hmi" || return 1
        if test -s "$R/state" && read state < "$R/state" && test "$state" = "$1"; then
            if test "$1" != PATCH_SESSION_RUNNING || test -d "$L"; then return 0; fi
        fi
        sleep 1
        n=$((n+1))
    done
    cat "$R/boot.log"
    return 1
}

snapshot() {
    kill -0 "$hmi" && "$P/supervisor" --owns "$owner" || exit 4
    echo NAP_CHECK "$1" "$2" "$hmi" "$owner"
    "$P/supervisor" --status || exit 5
    pidin ar
}

await_state WAITING_FOR_MEDIA || exit 3
while read tick process thread event candidate; do
    test "$process" = "pid=$hmi" && test "$event" = SUPERVISOR_SPAWNED || continue
    owner=$candidate
done < "$R/plugin.log"
snapshot 0 ready
sleep 8
for cycle in 1 2 3; do
    echo NAP_SLEEP "$cycle"
    sleep 5
    echo NAP_WAKE "$cycle"
    sleep 2
    echo "wake-$cycle" > "$P/generation"
    await_state PATCH_SESSION_RUNNING || exit 6
    snapshot "$cycle" active
    # Let the fixture compare two readable files until it has exited. Its
    # minimal grep checks the first line of the combined stdout/stderr log.
    echo offline > "$P/generation" || exit 7
    await_state RESTORED_WAITING_FOR_MEDIA || { cat "$R/patch.log"; exit 7; }
    rm -f "$P/generation" || exit 7
    await_state WAITING_FOR_MEDIA || exit 8
    test -d "$P/clean-wake-$cycle" && test ! -d "$L" && test ! -f "$R/blocked.identity" ||
        { cat "$R/boot.log" "$R/patch.log"; exit 9; }
    snapshot "$cycle" idle
done
echo NAP_ATTEMPTS
cat "$P/attempts" "$R/plugin.log" "$R/boot.log"
