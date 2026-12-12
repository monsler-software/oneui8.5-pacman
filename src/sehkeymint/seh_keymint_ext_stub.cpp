// A stand-in for Samsung's vendor.samsung.hardware.keymint.ISehKeyMintExtension.
//
// This is what makes the port boot more than once.
//
// Samsung's vold binds the metadata encryption key to a "root of trust" value.
// It asks keystore2 for it, writes it into a `rot` file beside the key, and on
// every later boot compares the two. Their keystore2 gets that value from this
// extension - the strings in the binary say so outright:
//
//   samsung_keystore_wrapper.rs: In get_rot_value::SehKeyMintExtension must be present.
//   samsung_keystore_wrapper.rs:143: get_rot_value failed.
//
// Nothing's phone has no such service, so keystore2's connect_skeymint_extension
// ends in NAME_NOT_FOUND, vold logs "getRotStr There is no rot value" and never
// writes the file. The first boot survives that - the key is new, there is
// nothing to compare against - but the second cannot reproduce the unwrapping
// and retries forever ("KeyStorage: Try to get rot value again"). That is why
// the second boot hangs at the Nothing logo instead of crashing, and why it
// leaves no log at all: it never gets far enough to start one.
//
// Unlike ISehHealth, this interface is looked up BY NAME, so a stand-in of ours
// is actually consulted. The interface was recovered from Samsung's own
// vendor.samsung.hardware.keymint-V{1,4}-ndk.so, whose exported symbols give
// the complete method list - three of them, identical in both versions:
//
//   attestKey(byte[], KeyParameter[], out SehAttestationResult)
//   encryptWithPasswordHwKey(byte, SehEncryptionParam, out SehEncryptionResult)
//   getLastFailedRot(out byte[])
//
// Only the last is on the boot path. Its transaction code is not written down
// anywhere, so it was read out of the client stub's own instructions:
//
//   BpSehKeyMintExtension::getLastFailedRot:
//       mov  w1, #0x3
//       bl   AIBinder_transact
//
// which also fixes the declaration order: attestKey 1, encryptWithPasswordHwKey
// 2, getLastFailedRot 3.
//
// WHAT THIS GIVES UP. The value below is a constant. There is no Samsung TEE
// application on this phone to derive a real one from, so the metadata key is
// no longer bound to the device's verified boot state: anyone with the metadata
// partition can unwrap it. On a bootloader-unlocked phone running a ported OS
// that guarantee was already gone, but this makes it explicit rather than
// implied. It is a deliberate trade for a device that boots twice, not an
// oversight, and it should not ship in anything claiming secure storage.
//
// The value is printable ASCII on purpose. vold prints it with %s
// ("getRotStr rot value : %s") and writes it to a file it later compares, so a
// value with no embedded zero bytes behaves the same whether it is treated as
// bytes or as a string.

#include <android/binder_ibinder.h>
#include <android/binder_status.h>
#include <android/binder_parcel.h>
#include <android/log.h>

#include <cstdint>
#include <cstring>

// Registering a service and running a binder thread pool are platform APIs, not
// NDK ones: the NDK sysroot ships binder_ibinder.h and binder_parcel.h but
// neither binder_manager.h nor binder_process.h. The symbols are exported by
// the device's libbinder_ndk.so, so declare them and link against it. Same
// approach as the ISehHealth stand-in.
extern "C" {
binder_status_t AServiceManager_addService(AIBinder* binder, const char* instance);
void AIBinder_markVintfStability(AIBinder* binder);
bool ABinderProcess_setThreadPoolMaxThreadCount(uint32_t numThreads);
void ABinderProcess_startThreadPool(void);
void ABinderProcess_joinThreadPool(void);
}

namespace {

constexpr const char* kTag = "SehKeyMintExtStub";
constexpr const char* kDescriptor = "vendor.samsung.hardware.keymint.ISehKeyMintExtension";
constexpr const char* kInstance = "vendor.samsung.hardware.keymint.ISehKeyMintExtension/default";

// Read out of BpSehKeyMintExtension's own disassembly; see the note above.
constexpr transaction_code_t kAttestKey = 1;
constexpr transaction_code_t kEncryptWithPasswordHwKey = 2;
constexpr transaction_code_t kGetLastFailedRot = 3;

// Fixed by the AIDL runtime, the same in every backend.
constexpr transaction_code_t kGetInterfaceVersion = 16777214;
constexpr transaction_code_t kGetInterfaceHash = 16777213;

// The donor ships both a V1 and a V4 build of this interface, but its own
// vendor manifest settles which one is live:
//
//   <hal format="aidl">
//     <name>vendor.samsung.hardware.keymint</name>
//     <fqname>ISehKeyMintExtension/default</fqname>
//   </hal>
//
// with no <version> element, which means version 1. The hash is one of the two
// forty-character constants in the V1 library; the other belongs to
// ISehKeyMintFactory, and nothing readable says which is which. It only matters
// to a client that compares hashes, and none on this path does.
constexpr int32_t kVersion = 1;
constexpr const char* kHash = "cd862ae2e49b54fc965dc1b99c218eb729c93bb1";

// The root of trust this device will use from now on. Constant by necessity -
// see the note above about what that costs. 64 printable characters, no zero
// bytes, so it survives being handled as either bytes or a string.
constexpr const char kRot[] = "5041434d414e2d4f4e455549382e352d524f542d76312d73746174696300000000";
constexpr int32_t kRotLength = static_cast<int32_t>(sizeof(kRot) - 1);

void logi(const char* message) {
    __android_log_write(ANDROID_LOG_INFO, kTag, message);
}

void* onCreate(void* args) { return args; }
void onDestroy(void* /*userData*/) {}

// A successful status is a single int32 zero on the wire - what
// android::binder::Status::writeToParcel emits with no exception, and what
// Java's Parcel.writeNoException writes. Written directly because the NDK does
// not declare AStatus_writeToParcel.
binder_status_t writeOk(AParcel* out) {
    return AParcel_writeInt32(out, 0);
}

binder_status_t onTransact(AIBinder* /*binder*/, transaction_code_t code,
                           const AParcel* /*in*/, AParcel* out) {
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

        case kGetLastFailedRot: {
            binder_status_t status = writeOk(out);
            if (status != STATUS_OK) return status;
            logi("getLastFailedRot: returning the static root of trust");
            return AParcel_writeByteArray(
                    out, reinterpret_cast<const int8_t*>(kRot), kRotLength);
        }

        case kAttestKey:
        case kEncryptWithPasswordHwKey:
            // Neither is reached while booting, and both would need a real
            // Samsung TEE behind them to mean anything. Refusing outright is
            // honest: the caller sees UNKNOWN_TRANSACTION rather than a made-up
            // success carrying an empty attestation or ciphertext, which would
            // be far harder to diagnose.
            __android_log_print(ANDROID_LOG_WARN, kTag,
                                "transaction %u refused: not implemented", code);
            return STATUS_UNKNOWN_TRANSACTION;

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

    // Marked VINTF-stable again, now that a declaration backs it.
    //
    // Three attempts, and each one moved the failure along:
    //
    //   1. marked stable, no declaration -> servicemanager refused the
    //      registration outright: "addService failed: -3", "Could not find
    //      ...ISehKeyMintExtension/default in the VINTF manifest".
    //   2. mark dropped -> registration succeeded and the service still lost a
    //      race, starting eleven seconds after keystore2 gave up. Fixed by
    //      moving it to class early_hal.
    //   3. early enough and registered -> pid 662 against keystore2's 664, no
    //      error logged, and keystore2 STILL reported "SehKeyMintExtension must
    //      be present". Because it looks the service up with
    //      waitForDeclaredService, which returns nothing for an interface no
    //      manifest declares. Registration was never the same thing as being
    //      findable.
    //
    // So the declaration is the missing half, and it now ships as a framework
    // manifest fragment - see vendor.samsung.hardware.keymint-ext.xml, which
    // follows Samsung's own precedent in that directory. With it in place the
    // mark is correct rather than a guess: this is what the real HAL is.
    AIBinder_markVintfStability(binder);

    binder_status_t status = AServiceManager_addService(binder, kInstance);
    if (status != STATUS_OK) {
        __android_log_print(ANDROID_LOG_ERROR, kTag,
                            "addService(%s) failed: %d", kInstance, status);
        AIBinder_decStrong(binder);
        return 1;
    }

    logi("registered; get_rot_value should now succeed");
    ABinderProcess_setThreadPoolMaxThreadCount(2);
    ABinderProcess_startThreadPool();
    ABinderProcess_joinThreadPool();
    return 0;
}
