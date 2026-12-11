#!/bin/sh
# V2: separate supervisor; stable process generations, no once-per-boot gate.
PATH=/bin:/usr/bin:/sbin:/usr/sbin:/opt/sys/bin
export PATH
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
R=/fs/ram3/nbt-bt-autostart
umask 077
test -f "$P/enabled" || exit 0
test "${1:-}" = --supervised || exec "$P/supervisor" --run
# Refuse a shell which lost the record lock across exec (including direct calls).
"$P/supervisor" --owns "$$" || exit 2
trap '"$P/ram_patch" --stop; exit 1' 1 2 15
echo "AUTOSTART_V2_ENTRY pid=$$"
state() {
    if test "${last_state:-}" != "$1"; then
        last_state=$1
        echo "$1"
        echo "$1" > "$R/state.tmp" && mv "$R/state.tmp" "$R/state"
    fi
}
verify() {
    while read expected size path; do
        test -n "$path" || return 1
        test -r "$path" && test ! -d "$path" || return 1
        actual=$(cksum < "$path") || return 1
        set -- $actual
        test "$#" -ge 2 && test "$1" = "$expected" && test "$2" = "$size" || return 1
    done < "$1"
}
verify "$P/package.cksum" || { state PACKAGE_REFUSED; exit 2; }
verify "$P/vehicle.cksum" || { state FIRMWARE_REFUSED; exit 2; }
# A guardian can finish rollback after the launcher has exited with an error.
# Trust only the current launched session, never an old log or a failed selftest.
guard_restored() {
    test -f "$R/recovery.identity" &&
        cmp -s "$R/recovery.identity" "$R/blocked.identity" || return 1
    grep -q '^PATCH_ACTIVE_UNTIL_MANUAL_ROLLBACK$' "$R/patch.log" &&
        grep -q '^ROLLBACK_CONFIRMED_BY_GUARD$' "$R/patch.log" || return 1
    test ! -d /fs/ram3/nbt-ram-patch.lock || return 1
    pidin arguments > "$R/recovery-processes.log" || return 1
    if grep -F "$P/ram_patch" "$R/recovery-processes.log"; then return 1;
    else test "$?" = 1 || return 1; fi
}
stable=0
while test -f "$P/enabled"; do
    # Never remove the writer/guardian lock or resume a stopped target here.
    if test -d /fs/ram3/nbt-ram-patch.lock; then
        stable=0; state WAITING_FOR_PATCH_OR_RESTORE; sleep 3; continue
    fi
    if ! "$P/ram_patch" --identity "$P/plan.txt" > "$R/identity.new" 2> "$R/check.log"; then
        stable=0; state WAITING_FOR_MEDIA; sleep 3; continue
    fi
    # --identity contains PID + start_time + address + verified ORIGINAL context.
    if test -f "$R/blocked.identity" && cmp -s "$R/blocked.identity" "$R/identity.new"; then
        stable=0
        if guard_restored; then
            state GUARD_RESTORED_COOLDOWN
            # Bound retry frequency, while allowing disable to stop us promptly.
            n=0
            while test "$n" -lt 10 && test -f "$P/enabled"; do
                sleep 3; n=$((n+1))
            done
            test -f "$P/enabled" || break
            # Repeat the original-byte/identity and process checks after waiting.
            if guard_restored &&
               "$P/ram_patch" --identity "$P/plan.txt" > "$R/identity.new" 2> "$R/check.log" &&
               cmp -s "$R/blocked.identity" "$R/identity.new"; then
                rm -f "$R/blocked.identity" "$R/recovery.identity" || exit 2
                state RESTORED_WAITING_FOR_MEDIA
            fi
        else
            state FAILED_GENERATION_NO_RETRY
            sleep 3
        fi
        continue
    fi
    if test -f "$R/stable.identity" && cmp -s "$R/stable.identity" "$R/identity.new"; then
        stable=$((stable+1))
    else
        cp "$R/identity.new" "$R/stable.identity" || exit 2
        stable=1
    fi
    state WAITING_FOR_STABLE_MEDIA
    if test "$stable" -lt 4; then sleep 3; continue; fi
    test -f "$P/enabled" || break
    # Also latch a failed native selftest; don't fork test children every wakeup.
    rm -f "$R/recovery.identity" || exit 2
    cp "$R/stable.identity" "$R/blocked.identity.tmp" &&
        mv "$R/blocked.identity.tmp" "$R/blocked.identity" || exit 2
    "$P/ram_patch" --selftest > "$R/selftest.log" 2>&1 || { state SELFTEST_REFUSED; exit 2; }
    # Revalidate identity after selftest; don't apply to a different generation.
    if ! "$P/ram_patch" --identity "$P/plan.txt" > "$R/identity.new" 2> "$R/check.log" ||
       ! cmp -s "$R/stable.identity" "$R/identity.new"; then
        stable=0; sleep 3; continue
    fi
    test -f "$P/enabled" || break
    test ! -d /fs/ram3/nbt-ram-patch.lock || { stable=0; continue; }
    # Bind recovery evidence to this launch. Clear the log before publishing the
    # identity so a crash here cannot reuse an earlier guardian confirmation.
    cp "$R/identity.new" "$R/blocked.identity.tmp" &&
        mv "$R/blocked.identity.tmp" "$R/blocked.identity" || exit 2
    test ! -f "$R/patch.log" || cp "$R/patch.log" "$R/patch.previous.log" || exit 2
    : > "$R/patch.log" || exit 2
    cp "$R/identity.new" "$R/recovery.identity.tmp" &&
        mv "$R/recovery.identity.tmp" "$R/recovery.identity" || exit 2
    state PATCH_SESSION_RUNNING
    "$P/ram_patch" --apply-enabled-identity "$P/plan.txt" "$R/identity.new" > "$R/patch.log" 2>&1
    result=$?
    echo "PATCH_SESSION_EXIT result=$result"
    if test "$result" = 0 && test ! -d /fs/ram3/nbt-ram-patch.lock &&
       grep -q '^ALL_ORIGINAL_BYTES_RESTORED$' "$R/patch.log"; then
        rm -f "$R/blocked.identity" "$R/recovery.identity" || exit 2
        state RESTORED_WAITING_FOR_MEDIA
    else
        state FAILED_GENERATION_NO_RETRY
    fi
    stable=0
    test -f "$P/enabled" || break
    sleep 10
done
state DISABLED
exit 0
