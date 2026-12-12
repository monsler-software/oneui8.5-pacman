// A stand-in for Samsung's vendor.samsung.hardware.health.ISehHealth.
//
// Samsung's BatteryService asks for this interface while starting, and on this
// device nobody answers: Nothing's vendor implements AOSP's
// android.hardware.health but not Samsung's extension of it. The Java proxy
// comes back null, and the first call on it takes system_server down with
//
//   FATAL EXCEPTION IN SYSTEM PROCESS: main
//   Failed to start service com.android.server.BatteryService
//   Caused by: NullPointerException: ... ISehHealth$Stub$Proxy.registerCallback
//
// which restarts zygote and with it the whole boot.
//
// This registers a binder under that name and answers every call successfully
// without doing anything. It is deliberately not an implementation: there is no
// Samsung health HAL underneath to forward to, so battery data still comes from
// the AOSP health HAL exactly as before. What this removes is the crash.
//
// The interface was recovered from Samsung's own
// vendor.samsung.hardware.health-V1-ndk.so, since no headers or .aidl ship with
// the device. Its exported symbols name the descriptor and the four methods:
//
//   registerCallback(ISehHealthInfoCallback)
//   unregisterCallback(ISehHealthInfoCallback)
//   update()
//   sehWriteEnableToParam(int, boolean)
//
// Transaction codes are not recorded anywhere we can read, but they do not
// matter here: every call gets the same empty success. The two meta-methods do
// matter, because a client may query them before anything else, and they have
// fixed codes defined by the AIDL runtime.

#include <android/binder_ibinder.h>
#include <android/binder_status.h>
#include <android/binder_parcel.h>
#include <android/binder_auto_utils.h>
#include <android/log.h>

#include <cstring>

// Registering a service and running a binder thread pool are platform APIs, not
// NDK ones: the NDK sysroot ships binder_ibinder.h and binder_parcel.h but
// neither binder_manager.h nor binder_process.h. The symbols themselves are
// exported by the device's libbinder_ndk.so - AServiceManager_addService,
// ABinderProcess_startThreadPool, ABinderProcess_joinThreadPool,
// ABinderProcess_setThreadPoolMaxThreadCount and AIBinder_markVintfStability
// are all there - so declare them here and link against that library.
extern "C" {
binder_status_t AServiceManager_addService(AIBinder* binder, const char* instance);
void AIBinder_markVintfStability(AIBinder* binder);
bool ABinderProcess_setThreadPoolMaxThreadCount(uint32_t numThreads);
void ABinderProcess_startThreadPool(void);
void ABinderProcess_joinThreadPool(void);
}

namespace {

constexpr const char* kTag = "SehHealthStub";
constexpr const char* kDescriptor = "vendor.samsung.hardware.health.ISehHealth";
constexpr const char* kInstance = "vendor.samsung.hardware.health.ISehHealth/default";

// Fixed by the AIDL runtime, the same in every backend.
constexpr transaction_code_t kGetInterfaceVersion = 16777214;
constexpr transaction_code_t kGetInterfaceHash = 16777213;

// Read out of the donor's own library. Only a client that compares hashes will
// ever look at it, and none on this path does.
constexpr const char* kHash = "3bab6273a5491102b29c9d7a1f0efa749533f46d";
constexpr int32_t kVersion = 1;

void logi(const char* message) {
    __android_log_write(ANDROID_LOG_INFO, kTag, message);
}

void* onCreate(void* args) { return args; }
void onDestroy(void* /*userData*/) {}

// A successful status is a single int32 zero on the wire. That is what
// android::binder::Status::writeToParcel emits when there is no exception, and
// what Java's Parcel.writeNoException writes, so both backends read it the same
// way. Writing it directly avoids AStatus_writeToParcel, which the NDK does not
// declare either.
binder_status_t writeOk(AParcel* out) {
    return AParcel_writeInt32(out, 0);
}

binder_status_t onTransact(AIBinder* /*binder*/, transaction_code_t code,
                           const AParcel* /*in*/, AParcel* out) {
    if (code == kGetInterfaceVersion) {
        binder_status_t status = writeOk(out);
        if (status != STATUS_OK) return status;
        return AParcel_writeInt32(out, kVersion);
    }

    if (code == kGetInterfaceHash) {
        binder_status_t status = writeOk(out);
        if (status != STATUS_OK) return status;
        return AParcel_writeString(out, kHash, static_cast<int32_t>(strlen(kHash)));
    }

    // registerCallback, unregisterCallback, update, sehWriteEnableToParam.
    // All four return void, so an empty success is a complete reply. The
    // callback the framework hands us is simply dropped: there is no health HAL
    // behind this to generate the updates it wants.
    logi("call accepted and ignored");
    return writeOk(out);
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

    // Declared in a VINTF manifest fragment, so the binder has to say so;
    // servicemanager rejects a declared interface served by an unmarked binder,
    // and clients that use waitForDeclaredService need the declaration.
    AIBinder_markVintfStability(binder);

    binder_status_t status = AServiceManager_addService(binder, kInstance);
    if (status != STATUS_OK) {
        __android_log_print(ANDROID_LOG_ERROR, kTag,
                            "addService(%s) failed: %d", kInstance, status);
        AIBinder_decStrong(binder);
        return 1;
    }

    logi("registered, answering every call with success");
    ABinderProcess_setThreadPoolMaxThreadCount(2);
    ABinderProcess_startThreadPool();
    ABinderProcess_joinThreadPool();
    return 0;
}
