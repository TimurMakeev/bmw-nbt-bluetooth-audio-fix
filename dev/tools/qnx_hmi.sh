#!/boot/bin/sh
# Only for the isolated, diskless HMI profile. No media writer is installed.
test "$0" = /probe/hmi.sh && test -x /probe/supervisor || exit 2
export PATH=/boot/bin
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
D=/var/opt/hmi/data/rw/Plugins/NbtBtAudioPatch
R=/fs/ram3/nbt-bt-autostart

stage() {
    mkdir /var/ram3 && ln -sP /var/ram3 /fs/ram3 && mkdir "$R" || return 2
    mkdir "$P" && mkdir -p "$D" || return 2
    cp /probe/plugin/* "$D/" && cp /probe/supervisor /probe/boot.sh "$P/" || return 2
    cp /probe/mock_media "$P/ram_patch" || return 2
    echo fixture > "$P/fixture"
    echo "2530922687 8 $P/fixture" > "$P/package.cksum"
    cp "$P/package.cksum" "$P/vehicle.cksum" || return 2
    echo enabled > "$P/enabled" || return 2
    echo HMI_PROBE_STAGED
}

owner() {
    test -s "$R/plugin.log" && test -s "$R/state" || return 1
    read state < "$R/state"
    test "$state" = WAITING_FOR_MEDIA || return 1
    while read tick process thread event candidate; do
        test "$process" = "pid=$hmi" && test "$event" = SUPERVISOR_SPAWNED || continue
        case "$candidate" in ''|*[!0-9]*) continue ;; esac
        test "$candidate" -gt 1 && test "$candidate" != "$hmi" || continue
        if "$P/supervisor" --owns "$candidate"; then
            pid=$candidate
            return 0
        fi
    done < "$R/plugin.log"
    return 1
}

await_owner() {
    n=0
    while test "$n" -lt 135; do
        owner && return 0
        if test "$n" = 5; then echo HMI_PROBE_WAIT; fi
        sleep 1
        n=$((n+1))
    done
    return 1
}

observe() {
    echo HMI_PROBE_PID "$hmi"
    await_owner || return 3
    first=$pid
    echo HMI_PROBE_FIRST "$first"
    sleep 7
    "$P/supervisor" --owns "$first" || return 4
    kill -9 "$first" || return 5
    # Signal delivery is asynchronous. Require an unlocked interval before
    # testing input and waiting for the plugin's next poll.
    retries=0
    while "$P/supervisor" --owns "$first"; do
        test "$retries" -lt 5 || return 5
        sleep 1
        retries=$((retries+1))
    done
    "$P/supervisor" --status
    test "$?" = 1 || return 5
    echo HMI_PROBE_KILLED "$first"
    await_owner && test "$pid" != "$first" || return 6
    second=$pid
    echo HMI_PROBE_SECOND "$second"
    sleep 17
    "$P/supervisor" --owns "$second" && kill -0 "$hmi" || return 7
    echo HMI_PROBE_STABLE "$second"
}

case "$1" in
stage) stage || exit 2 ;;
watch)
    hmi=$2
    observe
    rc=$?
    "$P/supervisor" --status
    cat "$R/plugin.log" "$R/boot.log"
    pidin ar
    echo HMI_PROBE_DONE "$rc"
    ;;
*) exit 2 ;;
esac
