// Translates the donor vibrator HAL's "activate" writes into what this phone's
// Awinic LRA actually understands, which is a RAM waveform: index, then play.
//
// THE PROBLEM. Haptics are inaudible even though every layer above looks
// healthy. Requests arrive - twelve in one boot, three of them from Honeyboard -
// and the transplanted HAL acts on all of them:
//
//   HW_API: do_on for timeoutMs: 7
//   HW_API: >> writeNode node:/leds/vibrator/duration val:7
//   HW_API: >> writeNode node:/leds/vibrator/activate val:1
//   HW_API: do_off
//   HW_API: >> writeNode node:/leds/vibrator/activate val:0
//
// That is the continuous-drive path, and it does nothing here. Measured on the
// device with the port_vib_lab bench:
//
//   duration 60..400 + activate 1/0      nothing, at any length
//   index 1 + play 1                     a clear click
//   index 2 + play 1                     a clear click
//   index 7 + play 1                     nothing - only a few slots are filled
//   play 1 with no index first           nothing - index does not persist
//
// So the actuator is fine and the driver is fine; the HAL simply drives the
// wrong nodes. Amplitude was never the issue: gain returns to 128 whatever init
// writes, because the HAL sets it per effect, and OneUI's own intensity sliders
// at maximum changed nothing.
//
// WHY NOT REPLACE THE HAL. Because Samsung's framework needs the donor's one.
// It extends android.hardware.vibrator with vendor.samsung.hardware.vibrator
// .ISehVibrator - thirty-odd methods - and VibratorManagerService dereferences
// that extension without a null check, which is what took system_server down
// when this port used Nothing's plain AOSP HAL. Writing a stand-in means
// implementing that whole surface by hand over raw binder.
//
// WHY NOT PATCH THE HAL'S CODE. The node paths are not simple pointers. Each is
// a std::string built at run time: thirty-two bytes copied out of .rodata, with
// the thirty-third character baked into the instruction stream as an immediate
// (mov w8, #0x65 - the final 'e' of "activate"). Editing a path means keeping
// its length and its last character, which rules out pointing it straight at
// "index" or "play".
//
// THE ARRANGEMENT. The HAL's activate path is rewritten in place to
// /dev/port_vibrator_trigger_pipe_e - exactly thirty-three characters, ending in
// the 'e' the code supplies - and this daemon owns that name. It is a FIFO, so
// nothing polls: the HAL's write wakes us, and each "1" becomes index + play,
// which is the sequence the bench proved. The HAL keeps doing everything else,
// extension and all, and never learns the difference.
//
// One thing the click cannot express is duration. A ringtone asks for a long
// vibration - activate 1 now, activate 0 a second later - so while the HAL holds
// it on, the waveform is replayed every kReplayMs. Touch feedback ends long
// before the first replay and stays a single click.
//
// The FIFO is opened O_RDWR and kept that way for the life of the process.
// Opening a FIFO read-only blocks until a writer arrives, and write-only blocks
// until a reader does; holding both ends means the HAL's open never stalls, even
// across our own restarts.

#include <fcntl.h>
#include <poll.h>
#include <sys/stat.h>
#include <sys/system_properties.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include <android/log.h>

namespace {

constexpr const char* kTag = "PortVibTrigger";

// Must match the string patched into the HAL binary, byte for byte.
constexpr const char* kFifoPath = "/dev/port_vibrator_trigger_pipe_e";

constexpr const char* kIndexNode = "/sys/class/leds/vibrator/index";
constexpr const char* kPlayNode = "/sys/class/leds/vibrator/play";
constexpr const char* kGainNode = "/sys/class/leds/vibrator/gain";

// The RAM slots, as felt on the device: 1 and 2 are a clean click, 3 is almost
// imperceptible, 4 is short and harsh, 5 is long but sounds like tearing, 7 is
// silent. So 1 for taps. Everything here is a property, because picking what
// feels right is a matter of taste and each rebuild costs half an hour.
constexpr const char* kIndexProp = "persist.port.vib.index";
constexpr const char* kLongIndexProp = "persist.port.vib.long_index";
constexpr const char* kGainProp = "persist.port.vib.gain";
constexpr const char* kReplayProp = "persist.port.vib.repeat_ms";

// A held effect is built by replaying the click, since the only long waveform
// in RAM is the unpleasant one. At 45 ms the repeats were felt as separate
// taps and at 25 ms they still were, so the default is tighter than both; the
// property is there to find the point where they fuse into a buzz.
constexpr int kReplayMsDefault = 15;

int readIntProp(const char* name, int fallback) {
    char value[PROP_VALUE_MAX] = {};
    if (__system_property_get(name, value) <= 0) return fallback;
    char* end = nullptr;
    long parsed = strtol(value, &end, 10);
    if (end == value) return fallback;
    return static_cast<int>(parsed);
}

bool writeNode(const char* path, int value) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        __android_log_print(ANDROID_LOG_ERROR, kTag, "open %s: %s", path, strerror(errno));
        return false;
    }
    char buf[16];
    int len = snprintf(buf, sizeof(buf), "%d", value);
    bool ok = write(fd, buf, static_cast<size_t>(len)) == len;
    if (!ok) {
        __android_log_print(ANDROID_LOG_ERROR, kTag, "write %s=%d: %s", path, value,
                            strerror(errno));
    }
    close(fd);
    return ok;
}

// index does not persist across plays - the bench showed a bare "play 1" after a
// previous play does nothing - so it is written every time.
//
// held is true for the replays that sustain a long effect, which may want a
// different slot from the one used for a tap; unset, it is the same.
void playOnce(bool held) {
    int gain = readIntProp(kGainProp, -1);
    if (gain >= 0) writeNode(kGainNode, gain);
    int index = readIntProp(kIndexProp, 1);
    if (held) index = readIntProp(kLongIndexProp, index);
    writeNode(kIndexNode, index);
    writeNode(kPlayNode, 1);
}

}  // namespace

int main() {
    // Stale FIFO from a previous boot or a previous run of this service: unlink
    // rather than reuse, so the HAL cannot end up holding a name we no longer
    // read from.
    unlink(kFifoPath);
    if (mkfifo(kFifoPath, 0666) != 0) {
        __android_log_print(ANDROID_LOG_ERROR, kTag, "mkfifo %s: %s", kFifoPath,
                            strerror(errno));
        return 1;
    }
    // mkfifo is masked by umask, and the HAL runs as system rather than root.
    chmod(kFifoPath, 0666);

    int fd = open(kFifoPath, O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        __android_log_print(ANDROID_LOG_ERROR, kTag, "open %s: %s", kFifoPath, strerror(errno));
        return 1;
    }

    __android_log_print(ANDROID_LOG_INFO, kTag, "listening on %s, index %d", kFifoPath,
                        readIntProp(kIndexProp, 1));

    bool on = false;
    for (;;) {
        struct pollfd pfd = {fd, POLLIN, 0};
        int replayMs = readIntProp(kReplayProp, kReplayMsDefault);
        if (replayMs < 5) replayMs = 5;
        int rc = poll(&pfd, 1, on ? replayMs : -1);
        if (rc < 0) {
            if (errno == EINTR) continue;
            __android_log_print(ANDROID_LOG_ERROR, kTag, "poll: %s", strerror(errno));
            return 1;
        }

        if (rc == 0) {
            // Nothing new and the HAL still holds it on: keep the motor going.
            playOnce(true);
            continue;
        }

        char buf[64];
        ssize_t n = read(fd, buf, sizeof(buf));
        if (n <= 0) continue;

        // The HAL writes a bare decimal, "1" to start and "0" to stop. Take the
        // last digit in the buffer: several writes can arrive coalesced, and it
        // is the most recent one that says what state we should be in.
        char last = 0;
        for (ssize_t i = 0; i < n; ++i) {
            if (buf[i] >= '0' && buf[i] <= '9') last = buf[i];
        }
        if (last == 0) continue;

        if (last == '0') {
            on = false;
            continue;
        }

        // A fresh "on": play immediately, then keep replaying until the HAL
        // says otherwise. Touch feedback sends its "0" within a few
        // milliseconds, so it never reaches the replay.
        on = true;
        playOnce(false);
    }
}
