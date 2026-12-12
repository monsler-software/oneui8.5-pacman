# План портирования One UI 8.5 на Nothing Phone (2a) (`Pacman`)

## 1. Что уже есть в проекте

- Стоковый полный OTA Nothing Phone (2a): `input/nothing/payload.bin`.
- Версия базы Nothing: Android 16, SDK 36, `Pacman_B4.1-260414-2141`, патч безопасности `2026-04-01`.
- Донор Samsung SM-A346B (`a34x`): полный комплект BL/AP/CP/CSC.
- Samsung `super.img` уже распакован в `extracted/samsung/partitions`.
- Стоковые разделы Nothing уже извлечены в `output`.
- Есть инструменты для распаковки payload, LP-разделов и EROFS.

Важная предварительная проверка: `test_odm/etc/build.prop` до сих пор указывает Android 15 / SDK 35. Это само по себе ещё не доказывает версию Samsung `system` (vendor/odm могут не обновлять вместе с framework), поэтому до начала порта необходимо извлечь и проверить `system`, `system_ext` и `product`. Если они не Android 16 / SDK 36 и не One UI 8.5, донор следует заменить.

## 2. Архитектура порта

Использовать схему **Samsung framework поверх аппаратной базы Nothing**:

- От Nothing обязательно оставить: `boot`, `init_boot`, `vendor_boot`, `dtbo`, `vendor`, `odm`, `vendor_dlkm`, `system_dlkm` и все firmware-разделы MediaTek.
- Из Samsung переносить только framework/UI и связанные с ними файлы: в основном `system`, `system_ext`, `product`, а отдельные компоненты — выборочно.
- Не прошивать на Nothing разделы Samsung `boot`, `vendor`, `odm`, `dtbo`, `vbmeta`, modem/CP, bootloader/BL или preloader.
- Не считать близость Dimensity 1080 и Dimensity 7200 Pro бинарной совместимостью: HAL, камера, дисплей, модем и энергопотребление должны работать через Nothing vendor.

Цель первого образа — не «полная прошивка», а минимальный загружаемый гибрид: стоковое ядро и vendor Nothing + минимально изменённый Samsung userspace.

## 3. Этап 0 — возможность безопасного восстановления

До первой прошивки:

1. Проверить разблокировку загрузчика и работу `adb`, bootloader fastboot и fastbootd.
2. Сохранить полный стоковый пакет той же версии, что стоит на телефоне.
3. Снять и сохранить текущие слоты, таблицу динамических разделов и AVB-информацию:
   - `fastboot getvar all`;
   - `adb shell getprop`;
   - `adb shell lpdump`;
   - копии `boot`, `init_boot`, `vendor_boot`, `dtbo`, `vbmeta*` обоих слотов.
4. Подтвердить рабочий способ возврата в сток без Android: fastboot/fastbootd или официальный recovery flow.
5. Не трогать `preloader`, `lk`, modem/NV-разделы и разделы калибровок. Не форматировать `persist`, `nvdata`, `nvram`, `protect*`.

Контрольная точка: стоковые образы можно прошить обратно, телефон снова загружается, IMEI и калибровки не потеряны.

## 4. Этап 1 — аудит донора и базы

Извлечь EROFS-разделы с сохранением `fs_config` и `file_contexts`, затем собрать отчёт по обеим прошивкам:

- `build.prop` из `system`, `system_ext`, `product`, `vendor`, `odm`;
- Android release/SDK, security patch, VNDK, shipping API level;
- список APEX/JAR в bootclasspath и system-server classpath;
- `system/etc/vintf/*`, `vendor/etc/vintf/*`, `odm/etc/vintf/*`;
- init-скрипты, fstab, linker namespaces;
- список HAL-сервисов и их интерфейсов;
- тип ФС, размер и фактический размер каждого логического раздела;
- AVB footer/descriptors и chained vbmeta.

Критерии продолжения:

- Samsung framework действительно One UI 8.5 и Android 16 / SDK 36;
- ABI — arm64, версия framework совместима с vendor API базы Nothing;
- набор `system/product/system_ext` помещается в динамическую группу Nothing либо может быть безопасно уменьшен;
- нет несовместимого требования к более новому ядру/GKI, чем в Nothing base.

Если SDK Samsung ниже 36, лучше найти корректный донор Android 16. Попытка смешать One UI framework SDK 35 со стоковым vendor Android 16 даст лишние проблемы с APEX, VINTF и системными разрешениями.

## 5. Этап 2 — воспроизводимое дерево сборки

Создать отдельные каталоги, не редактируя исходные образы на месте:

```text
work/base_nothing/       распакованные разделы Pacman
work/donor_samsung/      распакованные разделы Samsung
work/port/               собираемая файловая система
work/config/             fs_config, file_contexts, VINTF и списки изменений
dist/                    готовые образы и контрольные суммы
logs/                    логи загрузки и отчёты сравнения
```

Добавить скрипты с отдельными командами `extract`, `prepare`, `build`, `verify`. Каждый переносимый/удаляемый файл фиксировать в manifest-файле, чтобы сборка повторялась с нуля.

Инструментальный блокер в текущей папке: Windows-сборки `dump.erofs.exe`/`fsck.erofs.exe` завершаются с `0xc0000135`, то есть отсутствует runtime/DLL. До модификации образов нужно либо положить требуемые DLL рядом, либо использовать исправную статическую сборку EROFS-инструментов. Пересборка обязана сохранять UID/GID, mode, capabilities, xattrs и SELinux labels.

## 6. Этап 3 — минимальный framework-порт

1. Взять Samsung `system`, `system_ext`, `product` как исходную userspace-базу.
2. Вернуть из Nothing всё, что образует интерфейс с железом или vendor:
   - device-specific permissions/features;
   - MediaTek/Nothing framework compatibility XML;
   - vendor-facing init/property настройки;
   - аппаратные overlays, display cutout, density и конфигурацию яркости;
   - конфигурации audio, media codecs, thermal, power, USB и sensors, если framework читает их из system/product.
3. Удалить или отключить Samsung-сервисы, жёстко завязанные на отсутствующие Samsung HAL/TEE/Knox-компоненты, но вести точный список удалений.
4. Сохранить целостными связанные наборы Samsung APEX/JAR/APK. Не смешивать отдельные framework JAR или APEX разных релизов без анализа зависимостей и подписей.
5. Скорректировать свойства продукта (`brand`, `manufacturer`, `model`, `device`) только после первой загрузки. На раннем этапе важнее совместимость vendor, чем полный Samsung-spoof.
6. Удалить из init-конфигурации Samsung попытки запускать несуществующие device nodes/HAL, не затрагивая init Nothing в vendor/odm.

Контрольная точка: образ проходит статические проверки, в нём нет ссылок на отсутствующие библиотеки в критическом boot path.

## 7. Этап 4 — VINTF, библиотеки и SELinux

### VINTF

- Сравнить требования Samsung framework matrix с manifest Nothing vendor/odm.
- Для отсутствующих необязательных HAL отключить зависимую Samsung-функцию.
- Для обязательных интерфейсов использовать совместимые framework-side shims только там, где ABI понятен.
- Не копировать Samsung vendor HAL в Nothing vendor «для проверки»: это почти гарантированно приведёт к несовместимости ядра, устройств или TEE.
- Проверять результат через `checkvintf` до прошивки.

### Native-зависимости

- Проверить `DT_NEEDED` всех добавленных native-библиотек и сервисов.
- Устранить отсутствующие библиотеки, namespace violations и различия symbol version.
- Shims делать минимальными, документировать экспортируемые символы и не подменять ими security-critical библиотеки.

### SELinux

- Первый лог собирать максимально рано через `adb`, pstore/ramoops и recovery.
- Добавлять точечные правила по подтверждённым AVC denial.
- Не использовать blanket `allow`, отключение SELinux или постоянный permissive как конечное решение.
- После каждого набора правил возвращаться к enforcing и проверять отсутствие `neverallow` нарушений.

Контрольная точка: VINTF совместим, `servicemanager`/`hwservicemanager` запускаются, критические процессы не падают из-за linker или SELinux.

## 8. Этап 5 — сборка и первая прошивка

1. Восстановить EROFS-образы с исходными метаданными, labels и выравниванием.
2. Сверить размеры с максимальным размером динамической группы Pacman. Размер Samsung `super` (около 11,74 ГБ) нельзя принимать за лимит Nothing.
3. Для ранних тестов прошивать только изменённые логические разделы через **fastbootd**. Это проще откатывать, чем сразу собирать полный OTA.
4. AVB обрабатывать осознанно:
   - сохранить оригинальные vbmeta;
   - записать descriptors и rollback indexes;
   - на отладочной сборке использовать согласованную dev-схему проверки;
   - не прошивать случайные пустые `vbmeta*.img` без анализа цепочки подписей.
5. Активировать тестовый слот, не уничтожая заведомо рабочий второй слот, если разметка устройства это позволяет.

Первая цель загрузки:

```text
bootloader -> kernel Nothing -> init/vendor Nothing -> zygote -> SystemServer -> SystemUI/SetupWizard
```

Контрольная точка: есть `adb`, bootanimation не зациклен, SystemServer и SystemUI не уходят в crash loop.

## 9. Этап 6 — порядок запуска функций

Исправлять функции по слоям, не одновременно:

1. Загрузка, ADB, шифрование `/data`, экран и touch.
2. SystemUI, настройки, PackageManager, разрешения и пользовательский setup.
3. RIL: SIM, звонки, SMS, мобильные данные; затем IMS/VoLTE/VoWiFi.
4. Wi-Fi, Bluetooth, GNSS, USB.
5. Звук: динамики, микрофоны, разговорный тракт, Bluetooth audio.
6. Датчики, автояркость, вибрация, NFC.
7. Отпечаток и биометрический prompt.
8. Камеры: provider, preview, фото/видео, все сенсоры и стабилизация.
9. Аппаратное декодирование/кодирование, DRM/Widevine, защищённое воспроизведение.
10. Зарядка, thermal/power HAL, deep sleep, частоты экрана и энергопотребление.
11. Samsung-функции: Edge panels, темы, DeX-подобные компоненты и прочие надстройки — только после стабильного базового устройства.

Для каждой функции сохранять `logcat -b all`, `dmesg`, `getprop`, `dumpsys` соответствующего сервиса и список AVC. Один набор изменений — одна повторная проверка.

## 10. Типовые проблемные зоны именно этого порта

- **Samsung framework ↔ Nothing/MTK HAL:** главная зона несовместимости.
- **Камера:** Samsung Camera почти наверняка ожидает Samsung provider и proprietary stack; сначала следует добиться работы камеры через Nothing HAL с AOSP/совместимым клиентом.
- **RIL/IMS:** оставлять Nothing modem firmware, vendor RIL и IMS-компоненты единым набором; Samsung telephony overlay адаптировать сверху.
- **Отпечаток под экраном:** нужны Nothing HAL, permissions и overlay координат/яркости HBM.
- **Knox/TEE/Keystore:** Samsung Knox-функции без Samsung hardware trust chain полноценно не заработают; их сбои не должны блокировать загрузку.
- **APEX и подписи:** несовместимая смесь APEX/framework JAR часто приводит к раннему bootloop до появления полезного UI.
- **Разрешение/вырез/частота экрана:** нужны overlays Nothing, иначе возможны смещённый интерфейс, неверная плотность или отсутствие 120 Гц.
- **SELinux:** копирование Samsung policy целиком поверх Nothing policy недопустимо; объединять нужно по фактическим доменам и denials.

## 11. Критерии готовности

### Alpha

- стабильная загрузка и перезагрузка;
- работает ADB, экран, touch, Wi-Fi и базовый звук;
- нет постоянных crash loop критических сервисов.

### Beta

- SIM/RIL, мобильные данные, Bluetooth, GPS, sensors, fingerprint и базовая камера;
- SELinux enforcing;
- шифрование и блокировка экрана переживают перезагрузку;
- нет критического перегрева или разряда в idle.

### Release candidate

- звонки/IMS, обе камеры, NFC, DRM, запись видео, зарядка и OTA/чистая установка проверены;
- проходит длительный suspend/resume и стресс-тест;
- подготовлены flash-инструкция, список известных проблем, контрольные суммы и полный rollback-пакет.

## 12. Ближайшие действия для текущей папки

1. Починить/заменить EROFS runtime и извлечь build props Samsung `system/product/system_ext`.
2. Подтвердить, что донор действительно One UI 8.5 на Android 16.
3. Снять LP/VINTF/AVB-отчёты для Nothing и Samsung и сохранить их в `work/config`.
4. Распаковать `boot`, `init_boot`, `vendor_boot` Nothing для аудита ramdisk, ничего в них пока не меняя.
5. Написать воспроизводимые `extract/prepare/build/verify`-скрипты.
6. Собрать минимальный гибрид только из `system/system_ext/product` и проверить его статически.
7. Лишь после этого переходить к первой прошивке через fastbootd с готовым rollback.

