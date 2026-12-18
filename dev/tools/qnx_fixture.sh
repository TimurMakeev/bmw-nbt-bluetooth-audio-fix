#!/bin/sh
# Synthetic files and operations for the disposable probe guest ONLY.
# There is no executable media patcher in the simulated package.
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
L=/fs/ram3/nbt-ram-patch.lock
case "$0" in
*/cksum)
    # POSIX cksum of the single supported line "fixture" including LF.
    read line && test "$line" = fixture && ! read extra || exit 2
    echo "2530922687 8" ;;
*/cmp)
    test "$1" = -s || exit 2
    read a < "$2" && read b < "$3" && test "$a" = "$b" ;;
*/grep)
    test "$1" = -q && test "$2" = '^ALL_ORIGINAL_BYTES_RESTORED$' || exit 2
    read line < "$3" && test "$line" = ALL_ORIGINAL_BYTES_RESTORED ;;
*/ram_patch)
    case "$1" in
    --identity) test -f "$P/generation" && /boot/bin/cat "$P/generation" ;;
    --selftest) exit 0 ;;
    --apply-enabled-identity)
        read gen < "$3" && cmp -s "$3" "$P/generation" || exit 2
        /boot/bin/mkdir "$L" || exit 3
        echo "$gen" >> "$P/attempts"
        while test -f "$P/enabled" && cmp -s "$3" "$P/generation"; do sleep 1; done
        test ! -f "$P/fail_restore" || exit 3
        mv "$L" "$P/clean-$gen" || exit 3
        echo ALL_ORIGINAL_BYTES_RESTORED ;;
    *) exit 2 ;;
    esac ;;
*) exit 2 ;;
esac
