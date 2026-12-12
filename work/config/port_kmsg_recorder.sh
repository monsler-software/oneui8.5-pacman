#!/system/bin/sh
# DEBUG ONLY -- userspace log capture for the port bring-up.
#
# The kernel log belongs to kmsg_recorder2 now, a bare toybox dd with no shell
# in the path. This script does the two things that need a shell: it streams
# logcat to a file, and it syncs, because both that file and recorder2's writes
# to the raw partition go through the page cache and the boot can end without a
# clean unmount.
#
# It lives at /system/bin/port_sh, not /system/etc. Once linkerconfig started
# working there is a real ld.config.txt, and it binds its sections to
# directories - an executable outside /system/bin matches none of them and
# cannot run.
#
# Every command is called by absolute path: a service starts with no PATH of
# our choosing, and a silent "not found" here is indistinguishable from the
# failure we are trying to record.

LOG=/metadata/port_00f_trace
if ! echo "recorder alive" > "$LOG" 2>/dev/null; then
    LOG=/dev/port_00f_trace
    echo "recorder alive, /metadata refused the trace" > "$LOG" 2>/dev/null
fi
exec >> "$LOG" 2>&1
set -x
id
/system/bin/sync

MARK=/metadata/port_00c_recorder

# No block-device guards any more: they belonged to the version of this script
# that wrote kmsg itself, and on the last run they did their job too well -
# recorder2 had already written to the partition, so the "target not empty"
# check fired and this script exited before starting logcat.
#
# vold's own reason for failing came from here, so this is the part that
# matters now: logd is up long before anything interesting happens, and only
# init's messages reach kmsg, so everything else is only visible through logcat.
/system/bin/logcat -b all -v threadtime > /metadata/port_logcat.txt 2>&1 &
logpid=$!

# And init's own messages, which logcat does not carry: init logs to kmsg, and
# "logcat -b all" means all of logd's buffers, not the kernel's. A ten-minute
# run produced 19 MB of logcat containing exactly fifteen lines with "init" in
# them, every one of them from some vendor library rather than from init.
#
# The raw partition was supposed to cover this and does not. kmsg_recorder2 is
# "dd ... conv=notrunc", which starts at offset zero every time it is started,
# so each restart of that service overwrites the log from the beginning: the
# partition holds only the last run. Reading the first 48 MB of it returned
# records stamped 510 seconds in, and the early boot - the part that says which
# services init decided to start - was gone.
#
# A file on /metadata has none of that problem: the shell appends, restarts
# continue where the last one stopped, and it is pulled the same way as the
# logcat. /metadata is mounted well before this script runs.
/system/bin/cat /dev/kmsg >> /metadata/port_kmsg.txt 2>&1 &
kmsgpid=$!
/system/bin/sleep 2
/system/bin/sync

if kill -0 "$logpid" 2>/dev/null; then
    echo "logcat running as pid $logpid" > "$MARK.ddstate"
else
    echo "logcat exited early" > "$MARK.ddstate"
fi
if kill -0 "$kmsgpid" 2>/dev/null; then
    echo "kmsg running as pid $kmsgpid" >> "$MARK.ddstate"
else
    echo "kmsg exited early" >> "$MARK.ddstate"
fi
/system/bin/sync

# The vibrator probe that lived here is gone. It did its job: it identified the
# node as an Awinic LRA, ruled out /sys/class/timed_output and input
# force-feedback, and - the part that mattered - read gain=0 and vmax=0x00 off
# the driver before anything had touched it, which is why every activate the
# HAL sent moved nothing. Calibration now happens in init.rc instead, and
# leaving four sets of test pulses to fire on every single boot would be
# indistinguishable from the haptics actually working.


# The vibrator register watch that lived here is gone, and it is the prime
# suspect for the single unexplained buzz the phone produced while lying idle
# with the screen off. Nothing asked for those: VibratorManagerService logged
# five vibrations in a whole boot, every one of them TOUCH from the launcher or
# SystemUI, so the pulse never came through the framework at all. What did touch
# the driver every twenty seconds was this loop, and it read f0 - which on an
# Awinic LRA is not a stored number but a resonance measurement that drives the
# motor to take it. The readings moved between 1720 and 1728 from one sample to
# the next, which is a fresh measurement each time, not a cached value.
#
# It had already told us what it was for: gain sits at 128 no matter what init
# writes, because the HAL sets amplitude itself on every effect.

# Flush for everyone, and keep going even if logcat dies, so a hang is still
# committed to storage.
while true; do
    /system/bin/sync
    /system/bin/sleep 1
done
