#!/boot/bin/sh
test "$0" = /probe/bmw.sh && test "$1" = watch || exit 2
export PATH=/boot/bin
trap 'echo HMI_PROBE_DONE $?' EXIT
R=/fs/ram3/nbt-bt-autostart
P=/var/opt/hmi/data/rw/NbtBtAudioPatch
hmi=$2
echo BMW_HMI "$hmi"
n=0
while ! test -s "$R/state"; do
    test "$n" -lt 60 && kill -0 "$hmi" || exit 3
    sleep 1
    n=$((n+1))
done
echo BMW_READY "$hmi"
"$P/supervisor" --status
pidin ar
/probe/qnx_instance "$hmi" || { echo BMW_OBSERVER_ERROR "$?"; exit 5; }
kill -0 "$hmi" || exit 4
"$P/supervisor" --status
cat "$R/plugin.log" "$R/boot.log"
pidin ar
echo BMW_DONE "$hmi"
