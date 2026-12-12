// A stand-in for android.hardware.thermal.IThermal/default, and the fix for
// the phone freezing for up to fifteen seconds while you type.
//
// THE PROBLEM. Samsung's health HAL - the one this port transplants, because
// Samsung's framework dereferences the ISehHealth binder extension without a
// null check and takes system_server down without it - asks for the AIDL
// thermal HAL on every single battery query:
//
//   health-service:  [api] getHealthInfo() (u:1000 p:1634)
//   ServiceManagerCppClient: Waiting for service
//       'android.hardware.thermal.IThermal/default' on '/dev/binder'...
//   ServiceManagerCppClient: Service android.hardware.thermal.IThermal/default
//       didn't start. Returning NULL
//   sehhealth-service: tBinder.get() is null
//
// Five seconds per lookup, two or three lookups per call, and the caller is
// system_server's MAIN thread:
//
//   Binder transaction to android.os.IBatteryPropertiesRegistrar code 1
//       took 15053ms
//   Slow delivery took 15919ms main app=system_server main=true
//   ANR in com.exteragram.messenger
//
// While that thread is blocked nothing that needs system_server can draw, which
// is why the keyboard and Telegram freeze together for several seconds at a
// time. Nothing's phone ships a thermal HAL, but it is the HIDL 2.0 one
// (android.hardware.thermal@2.0-service.mtk); the AIDL interface Samsung's HAL
// asks for exists nowhere on this device.
//
// WHY THIS DOES NOT SIMPLY REGISTER AS THE THERMAL HAL. The framework already
// gets real temperatures today:
//
//   dumpsys thermalservice ->  ThermalHAL 2.0 connected: yes
//                              CPU 34.3  GPU 34.3  BATTERY 30.0  NPU 52.4
//
// and ThermalManagerService prefers AIDL over HIDL. A stand-in that answered
// "no sensors" would win that preference and blind the framework - thermal
// status for apps, Samsung's own thermal features - in exchange for fixing the
// freeze. Kernel-side protection (thermal_core, thermald) is independent and
// would be unaffected, so nothing would overheat, but it is still a bad trade.
//
// THE TRICK. The two consumers look the service up differently:
//
//   Samsung's health HAL    waitForService()          - does not need a
//                                                       VINTF declaration
//   ThermalManagerService   waitForDeclaredService()  - returns nothing for an
//                                                       interface no manifest
//                                                       declares
//
// So this registers WITHOUT AIBinder_markVintfStability and ships NO manifest
// fragment - deliberately, and unlike every other stand-in in this port. The
// health HAL finds it immediately and stops waiting; the framework never sees
// it and stays on HIDL 2.0 with real readings. That asymmetry is the whole
// design, and it is why there is no vendor.samsung.hardware.thermal-ext.xml
// beside this file.
//
// Since only the health HAL will ever call in, the answers can be minimal:
// empty lists and success. An empty AIDL list is a single int32 zero after the
// status, so none of the Temperature/CoolingDevice parcelables need to be
// encoded by hand.
//
// Interface and transaction codes recovered from the donor's own
// android.hardware.thermal-V2-ndk.so - the copy this port already installs
// beside the health service - reading the immediate loaded into w1 before each
// AIBinder_transact in BpThermal:
//
//   getCoolingDevices 1                     getCoolingDevicesWithType 2
//   getTemperatures 3                       getTemperaturesWithType 4
//   getTemperatureThresholds 5              getTemperatureThresholdsWithType 6
//   registerThermalChangedCallback 7        ...WithType 8
//   unregisterThermalChangedCallback 9
//   registerCoolingDeviceChangedCallbackWithType 10
//   unregisterCoolingDeviceChangedCallback 11

#include <android/binder_ibinder.h>
#include <android/binder_status.h>
#include <android/binder_parcel.h>
#include <android/log.h>

#include <cstdint>
#include <cstring>

// Platform rather than NDK, as with the other stand-ins: the sysroot has the
// parcel and ibinder headers but not binder_manager.h or binder_process.h.
// Note that AIBinder_markVintfStability is deliberately NOT declared here - it
// must not be called; see the note above.
extern "C" {
binder_status_t AServiceManager_addService(AIBinder* binder, const char* instance);
bool ABinderProcess_setThreadPoolMaxThreadCount(uint32_t numThreads);
void ABinderProcess_startThreadPool(void);
void ABinderProcess_joinThreadPool(void);
}

namespace {

constexpr const char* kTag = "ThermalShim";
constexpr const char* kDescriptor = "android.hardware.thermal.IThermal";
constexpr const char* kInstance = "android.hardware.thermal.IThermal/default";

constexpr transaction_code_t kGetCoolingDevices = 1;
constexpr transaction_code_t kGetCoolingDevicesWithType = 2;
constexpr transaction_code_t kGetTemperatures = 3;
constexpr transaction_code_t kGetTemperaturesWithType = 4;
constexpr transaction_code_t kGetTemperatureThresholds = 5;
constexpr transaction_code_t kGetTemperatureThresholdsWithType = 6;
constexpr transaction_code_t kRegisterThermalChangedCallback = 7;
constexpr transaction_code_t kRegisterThermalChangedCallbackWithType = 8;
constexpr transaction_code_t kUnregisterThermalChangedCallback = 9;
constexpr transaction_code_t kRegisterCoolingDeviceChangedCallbackWithType = 10;
constexpr transaction_code_t kUnregisterCoolingDeviceChangedCallback = 11;

constexpr transaction_code_t kGetInterfaceVersion = 16777214;
constexpr transaction_code_t kGetInterfaceHash = 16777213;

// From android.hardware.thermal-V2-ndk.so: the version the health service was
// built against, and the single forty-character constant in that library.
constexpr int32_t kVersion = 2;
constexpr const char* kHash = "2f49c78011338b42b43d5d0e250d9b520850cc1f";

void* onCreate(void* args) { return args; }
void onDestroy(void* /*userData*/) {}

// A successful status is a single int32 zero on the wire.
binder_status_t writeOk(AParcel* out) {
    return AParcel_writeInt32(out, 0);
}

// An empty AIDL list: status, then a count of zero. No element encoding needed,
// which is the whole reason this file is short.
binder_status_t writeEmptyList(AParcel* out) {
    binder_status_t status = writeOk(out);
    if (status != STATUS_OK) return status;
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

        // Everything that returns a list returns an empty one. The real
        // readings still reach the framework through the HIDL 2.0 HAL, which
        // this stand-in is careful not to displace.
        case kGetCoolingDevices:
        case kGetCoolingDevicesWithType:
        case kGetTemperatures:
        case kGetTemperaturesWithType:
        case kGetTemperatureThresholds:
        case kGetTemperatureThresholdsWithType:
            return writeEmptyList(out);

        // Callback registration succeeds and does nothing. Answering with an
        // exception here would be more literal but less safe: a caller that
        // treats registration failure as fatal would be worse off than one that
        // simply never gets a callback.
        case kRegisterThermalChangedCallback:
        case kRegisterThermalChangedCallbackWithType:
        case kUnregisterThermalChangedCallback:
        case kRegisterCoolingDeviceChangedCallbackWithType:
        case kUnregisterCoolingDeviceChangedCallback:
            return writeOk(out);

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

    // No AIBinder_markVintfStability, on purpose. Marking it would require a
    // manifest declaration, and a declaration is exactly what would let
    // ThermalManagerService's waitForDeclaredService find this and abandon the
    // HIDL HAL that actually reports temperatures. Unmarked and undeclared, it
    // is visible to waitForService - which is all Samsung's health HAL uses -
    // and invisible to the framework.
    binder_status_t status = AServiceManager_addService(binder, kInstance);
    if (status != STATUS_OK) {
        __android_log_print(ANDROID_LOG_ERROR, kTag,
                            "addService(%s) failed: %d", kInstance, status);
        AIBinder_decStrong(binder);
        return 1;
    }

    __android_log_write(ANDROID_LOG_INFO, kTag,
                        "registered; the health HAL should stop waiting five seconds a call");
    ABinderProcess_setThreadPoolMaxThreadCount(2);
    ABinderProcess_startThreadPool();
    ABinderProcess_joinThreadPool();
    return 0;
}
