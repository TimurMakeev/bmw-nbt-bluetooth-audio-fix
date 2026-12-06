#!/boot/bin/sh
# The HMI command is populated from the local emulator startup record.
test "$0" = /probe/lifecycle.sh && test -x /probe/plugin/lifecycle.so || exit 2
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
R=/fs/ram3/nbt-bt-autostart
/boot/bin/sh /probe/hmi.sh stage || exit 2

snapshot() {
    echo HMI_PROBE_SNAPSHOT "$1" "$owner"
    "$P/supervisor" --owns "$owner" || return 1
    /boot/bin/pidin ar
    "$P/supervisor" --status
}

await_worker() {
    n=0
    while test "$n" -lt 55; do
        if test -s "$R/plugin.log"; then
            while read tick proc thread event value; do
                test "$proc" = "pid=$hmi_probe_pid" || continue
                if test "$pass" = 1 && test "$event" = SUPERVISOR_SPAWNED; then
                    owner=$value
                fi
                if test "$event" = WORKER_ALIVE && test -n "$owner"; then
                    return 0
                fi
            done < "$R/plugin.log"
        fi
        kill -0 "$hmi_probe_pid" || return 1
        /boot/bin/sleep 1
        n=$((n+1))
    done
    return 1
}

for pass in 1 2; do
    @HMI_COMMAND@
    echo HMI_PROBE_LAUNCH "$pass" "$hmi_probe_pid"
    await_worker || { /boot/bin/pidin ar; exit 3; }
    if test "$pass" = 1; then
        echo HMI_PROBE_ORIGINAL "$hmi_probe_pid"
        /boot/bin/sleep 7
        snapshot original || exit 4
        echo HMI_PROBE_STOPPING "$hmi_probe_pid"
        kill -9 "$hmi_probe_pid" || exit 5
        wait "$hmi_probe_pid"
        echo HMI_PROBE_REAPED "$hmi_probe_pid" "$?"
        snapshot gap || exit 6
        /boot/bin/sleep 5
    else
        echo HMI_PROBE_RESTARTED "$hmi_probe_pid"
        snapshot restarted || exit 7
        /boot/bin/sleep 17
        kill -0 "$hmi_probe_pid" && snapshot stable || exit 8
    fi
done
/boot/bin/cat "$R/plugin.log" "$R/boot.log"
