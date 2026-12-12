#!/system/bin/sh
# DEBUG ONLY -- interactive bench for the Awinic LRA.
#
# Four builds were spent guessing at this motor because /sys/class/leds is
# denied to shell: every hypothesis cost a full image, a flash and a reboot.
# This turns that into one build. init starts the service on demand
# ("setprop ctl.start port_vib_lab"), it reads one command out of a debug
# property - shell is allowed to write those - does the work as root, logs the
# result to the PORTVIBLAB tag, and exits.
#
# Deliberately not a loop and not periodic: the watch that used to live in
# port_kmsg_recorder.sh read f0 every twenty seconds, and reading f0 on this
# driver is a resonance measurement that drives the motor - it was almost
# certainly the phantom buzz the phone gave while lying idle. Nothing here
# touches the hardware unless a command asks for it, and f0 is only read when
# explicitly requested.
#
# Usage from the host:
#   adb shell setprop debug.port.vib "dump"
#   adb shell setprop ctl.start port_vib_lab
#   adb logcat -d -s PORTVIBLAB
#
# Commands:
#   dump              every readable attribute, plus the write-only ones by name
#   read <name>       one attribute (use for f0, which vibrates when read)
#   w <name> <value>  write one attribute
#   pulse <ms>        duration=<ms>, activate 1, wait, activate 0
#   ram <index> <ms>  index=<index> then the same pulse - the RAM waveform path
#   seq <a> <b> ...   several commands separated by ';' in the property
#
# Everything is called by absolute path: a service starts with no PATH of our
# choosing, and a silent "not found" is indistinguishable from the failure we
# are trying to observe.

VIB=/sys/class/leds/vibrator
LOG=/system/bin/log
CAT=/system/bin/cat
SLEEP=/system/bin/sleep

say() { $LOG -t PORTVIBLAB "$*"; }

read_attr() {
    v=$($CAT "$VIB/$1" 2>&1)
    say "  $1 = $v"
}

write_attr() {
    if echo "$2" > "$VIB/$1" 2>/dev/null; then
        say "  wrote $1 = $2"
    else
        say "  FAILED to write $1 = $2"
    fi
}

# duration is in milliseconds and activate is edge triggered: 1 starts, 0 stops.
# The HAL drives it exactly this way, so a pulse here is directly comparable to
# what a keypress produces - the only difference being the length we choose.
pulse() {
    ms=$1
    write_attr duration "$ms"
    write_attr activate 1
    # sleep takes seconds; anything under a second needs the decimal form.
    $SLEEP "0.$(printf '%03d' $((ms + 20)))"
    write_attr activate 0
    say "  pulse of ${ms}ms done"
}

run_one() {
    set -- $1
    cmd=$1; shift
    case "$cmd" in
        dump)
            say "--- attributes"
            for n in gain vmax duration activate state brightness index waveform \
                     lra_resistance trigger activate_mode loop rtp_going ram_update; do
                if [ -r "$VIB/$n" ]; then
                    read_attr "$n"
                elif [ -e "$VIB/$n" ]; then
                    say "  $n = <exists, not readable>"
                fi
            done
            say "--- f0 not read here: reading it runs a resonance sweep"
            say "--- directory listing"
            for f in "$VIB"/*; do say "  $(basename $f)"; done
            ;;
        read)  read_attr "$1" ;;
        w)     write_attr "$1" "$2" ;;
        pulse) pulse "${1:-60}" ;;
        ram)
            write_attr index "${1:-1}"
            pulse "${2:-60}"
            ;;
        "")    ;;
        *)     say "  unknown command: $cmd" ;;
    esac
}

CMD=$(/system/bin/getprop debug.port.vib)
say "=== command: [$CMD]"
if [ -z "$CMD" ]; then
    say "  nothing to do; set debug.port.vib first"
    exit 0
fi

# ';' separates steps, so a single property can carry a whole experiment.
OLDIFS=$IFS
IFS=';'
for step in $CMD; do
    IFS=$OLDIFS
    run_one "$step"
    IFS=';'
done
IFS=$OLDIFS
say "=== done"
