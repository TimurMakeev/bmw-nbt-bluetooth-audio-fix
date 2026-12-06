#!/boot/bin/sh
test "$0" = /probe/run.sh && test -x /probe/supervisor || exit 2
export PATH=/boot/bin
mkdir /var/ram3 || exit 2
ln -sP /var/ram3 /fs/ram3 || exit 2
ls -ld /fs/ram3 /bin/sh /dev/null
mkdir -p /fs/ram3/probe || exit 2
cp /probe/* /fs/ram3/probe/ || exit 2
cd /fs/ram3/probe || exit 2
ls -l
export LD_LIBRARY_PATH=/opt/hmi/lib:/opt/sys/lib:/lib:/usr/lib:/boot/lib
./supervisor --selftest
echo RESULT supervisor $?
./ram_patch.experimental --selftest
echo RESULT ram $?
./loader_check /fs/ram3/probe/libNbtBtAudioPatch.so
echo RESULT loader $?
LD_DEBUG=libs ./loader_check /fs/ram3/probe/libNbtBtAudioPatch.so
echo RESULT debug $?
./loader_check ./libNbtBtAudioPatch.so
echo RESULT relative $?
./v1-ram_patch.experimental --selftest
echo RESULT v1_ram $?
./v1-loader_check ./v1-libNbtBtAudioPatch.so
echo RESULT v1_on_v1 $?
./v1-loader_check ./libNbtBtAudioPatch.so
echo RESULT v1_on_v2 $?
./loader_check ./v1-libNbtBtAudioPatch.so
echo RESULT v2_on_v1 $?
./loader_check /boot/lib/libm.so.2
invalid=$?
./loader_check /probe/no-plugin-here.so
missing=$?
echo "NEGATIVE_LOADER invalid=$invalid missing=$missing"
test "$invalid" = 3 && test "$missing" = 2 && echo INVALID_PLUGINS_REJECTED
echo RESULT negative_loader $?

# A stand-in shell tests only lock ownership and exit. No media writer.
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
R=/fs/ram3/nbt-bt-autostart
lock_cycle() {
    mkdir "$P" || return 2
    cp supervisor "$P/supervisor" || return 2
    echo enabled > "$P/enabled" || return 2
    cat > "$P/boot.sh" <<'END'
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
"$P/supervisor" --owns "$$" || exit 2
echo "$$" >> "$P/owners"
while test -f "$P/enabled"; do /boot/bin/sleep 1; done
END
    ./supervisor --run &
    first=$!
    sleep 1
    ./supervisor --owns "$first" || return 3
    ./supervisor --run || return 4
    ./supervisor --owns "$first" || return 5
    kill -9 "$first" || return 6
    wait "$first"
    ./supervisor --status
    test "$?" = 1 || return 7
    ./supervisor --run &
    second=$!
    sleep 1
    ./supervisor --owns "$second" || return 8
    rm -f "$P/enabled" || return 9
    wait "$second" || return 10
    ./supervisor --status
    test "$?" = 1 || return 11
    { read a && read b && ! read c; } < "$P/owners" || return 12
    test "$a" = "$first" && test "$b" = "$second" && test "$a" != "$b" || return 13
    echo LOCK_CYCLE_OK
}
lock_cycle
rc=$?
echo RESULT lock_cycle $rc
if test "$rc" = 0; then
    # Negative test of the original boot.sh with a missing package entry.
    cp boot.sh "$P/boot.sh"
    echo "1 1 $P/missing" > "$P/package.cksum"
    echo enabled > "$P/enabled"
    ./supervisor --run
    code=$?
    cat "$R/boot.log"
    read state < "$R/state"
    echo "INCOMPLETE_PACKAGE_EXIT $code"
    test "$code" = 2 && test "$state" = PACKAGE_REFUSED
    echo RESULT refusal $?
fi

await_line() {
    tries=0
    while test "$tries" -lt 30; do
        if test -f "$1" && read current < "$1" && test "$current" = "$2"; then
            echo SIM "$current"
            return 0
        fi
        sleep 1
        tries=$((tries+1))
    done
    return 1
}

simulate() {
    # Real supervisor and boot.sh. Synthetic one-line identities and text tools.
    cp mock_media "$P/ram_patch" || return 2
    echo fixture > "$P/fixture"
    echo "2530922687 8 $P/fixture" > "$P/package.cksum"
    cp "$P/package.cksum" "$P/vehicle.cksum" || return 2
    ./supervisor --run &
    owner=$!
    await_line "$R/state" WAITING_FOR_MEDIA || return 3
    ./supervisor --owns "$owner" || return 4
    echo generation-A > "$P/generation"
    await_line "$R/state" WAITING_FOR_STABLE_MEDIA || return 5
    await_line "$P/attempts" generation-A || return 6
    echo generation-B > "$P/generation"
    await_line "$R/state" RESTORED_WAITING_FOR_MEDIA || return 7
    await_line "$R/state" PATCH_SESSION_RUNNING || return 8
    test -d "$P/clean-generation-A" || return 9
    sleep 1
    echo fail > "$P/fail_restore"
    echo generation-C > "$P/generation"
    await_line "$R/state" FAILED_GENERATION_NO_RETRY || return 10
    await_line "$R/state" WAITING_FOR_PATCH_OR_RESTORE || return 11
    sleep 4
    ./supervisor --owns "$owner" || return 12
    test -d /fs/ram3/nbt-ram-patch.lock || return 13
    rm -f "$P/enabled"
    wait "$owner" || return 14
    await_line "$R/state" DISABLED || return 15
    { read one && read two && ! read third; } < "$P/attempts" || return 16
    test "$one" = generation-A && test "$two" = generation-B || return 17
    echo SIMULATION_OK
}
if test "$rc" = 0; then
    simulate
    echo RESULT simulation $?
    cat "$R/boot.log"
fi
echo PROBE_DONE
