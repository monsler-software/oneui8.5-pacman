// A stand-in for Samsung's vendor.samsung.hardware.bluetooth.ISehBluetooth.
//
// This one is not about making something work - Bluetooth already works, the
// stack falls back to HIDL on its own. It is about the ten seconds the phone
// spends doing nothing while it finds that out.
//
// Measured on the device: 1771 of these, all from system_server, all one second
// apart:
//
//   libbinder.ServiceManagerCppClient: Waited one second for
//     vendor.samsung.hardware.bluetooth.ISehBluetooth/default
//     (is service started? ...)
//
// and the visible consequence, also measured:
//
//   libbinder.Binder: Binder transaction to android.bluetooth.IBluetoothManager
//     code 5 took 10001ms
//
// Ten thousand and one milliseconds is the caller's timeout, not a coincidence:
// Settings' Connections page calls IBluetoothManager, system_server blocks
// waiting for a HAL extension that does not exist on this phone, and the page
// sits on a black screen until the transaction gives up. The quick-settings
// Bluetooth tile freezes the same way and for the same reason, while pairing
// from the "headphones found" notification works, because that path does not
// go through this call.
//
// waitForService blocks whether or not anything is declared, so there is no
// declaration to remove and no flag to flip. The only way to end the wait is
// for something to answer.
//
// The interface came out of the donor's own
// vendor/lib64/vendor.samsung.hardware.bluetooth-V1-ndk.so, which is where it
// hid - vendor, not system, which is why an earlier search of the system half
// found nothing. Its exported symbols give the whole interface, four methods:
//
//   writeFile(SehFile, String)      -> bool
//   readFile(SehFile)               -> String
//   setProperty(SehProperty, String)-> bool
//   getProperty(SehProperty)        -> String
//
// The transaction codes are not written down anywhere, so they were read out of
// BpSehBluetooth's own instructions, the same way the keymint stand-in's were:
//
//   BpSehBluetooth::writeFile     mov w1, #0x1 ; bl AIBinder_transact
//   BpSehBluetooth::readFile      mov w1, #0x2
//   BpSehBluetooth::setProperty   mov w1, #0x3
//   BpSehBluetooth::getProperty   mov w1, #0x4
//
// WHAT THIS DOES NOT DO. It answers; it does not pretend to have done anything.
// getProperty and readFile return an empty string, setProperty and writeFile
// return false. These are Samsung's own tuning knobs over their own Bluetooth
// firmware files, and there is nothing on this phone for them to act on - a
// fabricated "true" would only move the confusion somewhere harder to find.
// Every call is logged with its enum value, so if some feature turns out to
// need a real answer, the log will name which knob it asked for.

#include <android/binder_ibinder.h>
#include <android/binder_status.h>
#include <android/binder_parcel.h>
#include <android/log.h>

#include <cstdint>
#include <cstring>

// Platform, not NDK: the sysroot has binder_ibinder.h and binder_parcel.h but
// neither binder_manager.h nor binder_process.h. Declared here and linked
// against the device's own libbinder_ndk.so, as with the other stand-ins.
extern "C" {
binder_status_t AServiceManager_addService(AIBinder* binder, const char* instance);
void AIBinder_markVintfStability(AIBinder* binder);
bool ABinderProcess_setThreadPoolMaxThreadCount(uint32_t numThreads);
void ABinderProcess_startThreadPool(void);
void ABinderProcess_joinThreadPool(void);
}

namespace {

constexpr const char* kTag = "SehBluetoothStub";
constexpr const char* kDescriptor = "vendor.samsung.hardware.bluetooth.ISehBluetooth";
constexpr const char* kInstance = "vendor.samsung.hardware.bluetooth.ISehBluetooth/default";

// Read out of BpSehBluetooth's disassembly; see the note above.
constexpr transaction_code_t kWriteFile = 1;
constexpr transaction_code_t kReadFile = 2;
constexpr transaction_code_t kSetProperty = 3;
constexpr transaction_code_t kGetProperty = 4;

// Fixed by the AIDL runtime, the same in every backend.
constexpr transaction_code_t kGetInterfaceVersion = 16777214;
constexpr transaction_code_t kGetInterfaceHash = 16777213;

// The donor's vendor manifest declares the interface with no <version>, which
// means 1, and the library is the -V1- build. The hash is the single
// forty-character constant in it, so unlike the keymint case there is no
// ambiguity about which interface it belongs to.
constexpr int32_t kVersion = 1;
constexpr const char* kHash = "993aee80133bfa126db7732ac58cc91e64b2f51c";

void* onCreate(void* args) { return args; }
void onDestroy(void* /*userData*/) {}

// A successful status is a single int32 zero on the wire - what
// android::binder::Status::writeToParcel emits with no exception. Written
// directly because the NDK does not declare AStatus_writeToParcel.
binder_status_t writeOk(AParcel* out) {
    return AParcel_writeInt32(out, 0);
}

// Both file and property selectors are AIDL enums, so an int32 on the wire.
// Reading it is not needed to answer, but it is the only way to find out what
// the framework actually wants from this interface.
int32_t readSelector(const AParcel* in) {
    int32_t value = -1;
    if (AParcel_readInt32(in, &value) != STATUS_OK) return -1;
    return value;
}

binder_status_t onTransact(AIBinder* /*binder*/, transaction_code_t code,
                           const AParcel* in, AParcel* out) {
    switch (code) {
        case kGetInterfaceVersion: {
            binder_status_t status = writeOk(out);
            if (status != STATUS_OK) return status;
            return AParcel_writeInt32(out, kVersion);
        }

        case kGetInterfaceHash: {
            binder_status_t status = writeOk(out);
            if (status != STATUS_OK) return status;
            return AParcel_writeString(out, kHash, static_cast<int32_t>(strlen(kHash)));
        }

        case kGetProperty: {
            int32_t which = readSelector(in);
            __android_log_print(ANDROID_LOG_INFO, kTag,
                                "getProperty(%d): no value on this device", which);
            binder_status_t status = writeOk(out);
            if (status != STATUS_OK) return status;
            return AParcel_writeString(out, "", 0);
        }

        case kReadFile: {
            int32_t which = readSelector(in);
            __android_log_print(ANDROID_LOG_INFO, kTag,
                                "readFile(%d): no such file on this device", which);
            binder_status_t status = writeOk(out);
            if (status != STATUS_OK) return status;
            return AParcel_writeString(out, "", 0);
        }

        case kSetProperty: {
            int32_t which = readSelector(in);
            __android_log_print(ANDROID_LOG_INFO, kTag,
                                "setProperty(%d): declined, nothing to set", which);
            binder_status_t status = writeOk(out);
            if (status != STATUS_OK) return status;
            return AParcel_writeBool(out, false);
        }

        case kWriteFile: {
            int32_t which = readSelector(in);
            __android_log_print(ANDROID_LOG_INFO, kTag,
                                "writeFile(%d): declined, nothing to write", which);
            binder_status_t status = writeOk(out);
            if (status != STATUS_OK) return status;
            return AParcel_writeBool(out, false);
        }

        default:
            __android_log_print(ANDROID_LOG_WARN, kTag,
                                "unexpected transaction %u", code);
            return STATUS_UNKNOWN_TRANSACTION;
    }
}

}  // namespace

int main() {
    AIBinder_Class* clazz =
            AIBinder_Class_define(kDescriptor, onCreate, onDestroy, onTransact);
    if (clazz == nullptr) {
        __android_log_write(ANDROID_LOG_ERROR, kTag, "AIBinder_Class_define failed");
        return 1;
    }

    AIBinder* binder = AIBinder_new(clazz, nullptr);
    if (binder == nullptr) {
        __android_log_write(ANDROID_LOG_ERROR, kTag, "AIBinder_new failed");
        return 1;
    }

    // Requires the manifest fragment that ships beside this - servicemanager
    // refuses to register a VINTF-stable binder for an interface no manifest
    // declares. That lesson cost three builds with the keymint stand-in; see
    // vendor.samsung.hardware.bluetooth-ext.xml.
    AIBinder_markVintfStability(binder);

    binder_status_t status = AServiceManager_addService(binder, kInstance);
    if (status != STATUS_OK) {
        __android_log_print(ANDROID_LOG_ERROR, kTag,
                            "addService(%s) failed: %d", kInstance, status);
        AIBinder_decStrong(binder);
        return 1;
    }

    __android_log_write(ANDROID_LOG_INFO, kTag,
                        "registered; system_server should stop waiting a second at a time");
    ABinderProcess_setThreadPoolMaxThreadCount(2);
    ABinderProcess_startThreadPool();
    ABinderProcess_joinThreadPool();
    return 0;
}
