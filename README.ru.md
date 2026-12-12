# One UI 8.5 для Nothing Phone (2a), Pacman

[English](README.md) | [Русский](README.ru.md)

Экспериментальный порт Samsung framework поверх аппаратной базы Nothing.
Скрипты, исходники вспомогательных служб, конфигурация и история изменений сохранены.
Архивы прошивок, готовые образы, распакованные файловые системы и логи удалены при
подготовке к публикации. Для сборки нужно заново получить исходные прошивки.

## Что нужно для восстановления окружения

Существующие Python-скрипты сборки рассчитаны на **Windows x64 + MSYS2**, проверки
написаны для **WSL/Linux**. В них используются Windows-инструменты .exe и путь
C:\msys64\usr\bin. Для работы целиком в Linux эти пути нужно адаптировать.

- Python 3.10 или новее, Git, PowerShell и tar.
- MSYS2 в C:\msys64: компилятор C/C++, make, autoconf, automake, libtool, pkg-config,
  LZ4 и заголовки библиотек LZ4/LZMA; при необходимости zstd, libdeflate и libuuid.
- WSL с Bash, erofs-utils и secilc для проверки EROFS и SELinux. fsck.erofs должен
  поддерживать --extract, --path, --overwrite и --no-preserve; dump.erofs — --path.
  Если пакет дистрибутива слишком старый, соберите версию из tools/dependencies.lock.json
  с сохранённым патчем в отдельном Linux-каталоге.
- Android SDK Platform Tools (adb/fastboot) нужны для работы с устройством.
  SDK Build Tools (aapt2/zipalign), JDK и Android NDK r27 нужны для исследования APK/JAR
  и пересборки собственных служб. Для сборки образов из сохранённых файлов NDK не нужен.
- Диск с поддержкой файлов больше 4 ГБ. Планируйте **150–200 ГБ свободного места**
  для полного рабочего окружения: это запас относительно прежних 143 ГБ проекта.

## Исходные прошивки и ожидаемые пути

Используйте те же версии: размеры, смещения бинарных правок и контрольные суммы
сохранённой конфигурации относятся к ним.

| Источник | Версия | Что положить локально |
| --- | --- | --- |
| Nothing Phone (2a), Pacman | Android 16 / SDK 36, Pacman_B4.1-260414-2141, патч 2026-04-01 | Полный OTA: payload.bin в input/nothing/payload.bin |
| Samsung Galaxy A34, SM-A346B / a34x | A346BXXSGFZG4, CSC A346BOXMGFZG4, Android 16 / SDK 36, One UI 80500, патч 2026-07-05 | AP_A346BXXSGFZG4_A346BXXSGFZG4_MQB112103238_REV00_user_low_ship_MULTI_CERT_meta_OS16.tar.md5 в input/samsung/ |
| Lunaris, Pacman, необязательно | Lunaris-AOSP-Pacman-OFFICIAL-3.12-GMS-2026080917.zip | Нужен для восстановления dist/lunaris_rollback и диагностических boot-образов |
| Сторонний порт для Infinix, необязательно | OneUI8.5_X678B.zip | Использовался для сравнения, в основной сборке не нужен |

Получите полный OTA Nothing и нужную сборку Samsung самостоятельно из источника,
которому доверяете. Ссылки на исходные загрузки в старом проекте не сохранились;
имена и версии выше не означают, что архивы включены в репозиторий. BL/CP/CSC/HOME_CSC
были в рабочей папке Samsung, но для извлечения framework-разделов нужен AP.
Подробные имена, размеры и доступные контрольные суммы сохранены в
work/config/source-firmware.json и work/config/source-firmware/nothing/payload_properties.txt.

## Python и инструменты

Все команды запускаются из корня проекта. Пример расположения —
D:\OneUI-8.5-Pacman; если путь другой, замените его в примерах.

~~~powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python scripts/setup_tools.py
python scripts/restore_source_snapshots.py
~~~

Версии всех сторонних Git-репозиториев зафиксированы в tools/dependencies.lock.json.
setup_tools.py скачивает их на указанных коммитах и применяет локальные патчи.
Чтобы также получить исследовательские инструменты, используйте --all.
В tools/smali сохранены использовавшиеся JAR-файлы версии 3.0.10.

restore_source_snapshots.py возвращает небольшие файлы из extracted/,
на которые ссылаются манифесты сборки. Он проверяет SHA-256 и не заменяет отличающиеся
локальные файлы. Это только XML/CIL/RC и метаданные; образы он не восстанавливает.
Исторические файлы из work/port тоже сохранены в снимках, но по умолчанию не
разворачиваются, чтобы не мешать port.py prepare.

Соберите EROFS-инструменты в терминале **MSYS2 MSYS** после установки зависимостей:

~~~bash
cd /d/OneUI-8.5-Pacman/tools/erofs-utils
./autogen.sh
./configure --enable-lz4 --enable-lzma
make -j"$(nproc)"
~~~

Проверьте наличие tools/erofs-utils/mkfs/mkfs.erofs.exe и
tools/erofs-utils/fsck/fsck.erofs.exe. Во время сборки им нужен MSYS2 runtime из
C:\msys64\usr\bin; Python-скрипты добавляют этот каталог в PATH сами.

## Получение образов разделов

После скачивания Nothing OTA извлеките из него payload.bin в input/nothing/.
В активированном Python-окружении:

~~~powershell
python tools/payload_dumper/payload_dumper.py input/nothing/payload.bin --out output
~~~

Для Samsung извлеките super.img.lz4 из AP-архива, распакуйте LZ4 и Android sparse:

~~~powershell
New-Item -ItemType Directory -Force input/samsung/ap, extracted/samsung/ap, extracted/samsung/partitions | Out-Null
tar -xf input/samsung/AP_A346BXXSGFZG4_A346BXXSGFZG4_MQB112103238_REV00_user_low_ship_MULTI_CERT_meta_OS16.tar.md5 -C input/samsung/ap super.img.lz4
& 'C:\msys64\usr\bin\lz4.exe' -d input/samsung/ap/super.img.lz4 extracted/samsung/ap/super.img
python scripts/sparse_to_raw.py extracted/samsung/ap/super.img extracted/samsung/ap/super.unsparse.img
python tools/lpunpack/lpunpack.py extracted/samsung/ap/super.unsparse.img extracted/samsung/partitions
~~~

Для текущей сборки нужны Samsung system.img, system_ext.img и product.img
в extracted/samsung/partitions/, а также разделы Nothing в output/.
Ожидаемые SHA-256 донорских образов записаны в work/config/port_manifest.json.

## Пересборка сохранённого состояния

После подготовки инструментов и образов:

~~~powershell
python scripts/restore_source_snapshots.py --check
python scripts/build_images.py
python scripts/build_super.py
python scripts/prepare_avb.py
python scripts/build_rollback.py
~~~

Результаты появятся в dist/first_boot/ и dist/rollback/.
Текущая сборка читает **work/config/*-result.json**: это входные данные, а не
удаляемые логи. Файлы *.json.disabled в эту выборку не входят. Для пересборки
сохранённого состояния не нужно применять подряд все исторические overlays-v1…v82
или вызывать port.py prepare. Полная распаковка нужна для исследования и редактирования
дерева, а build_images.py пересобирает донорские EROFS-образы с сохранёнными слоями.

В work/config оставлены используемые APEX/JAR/SO и бинарники служб: удаление всех
бинарных файлов лишило бы порт необходимых правок. Конфигурация соответствует
экспериментальной отладочной сборке. Архивные отчёты прежних образов находятся
в docs/reports/; их наличие не означает, что эти образы есть в свежем клоне.

Для полной распаковки и нового аудита доступны:

~~~powershell
python scripts/extract_all.py
python scripts/port.py audit
python scripts/port.py prepare
~~~

На файловой системе без чувствительности к регистру при полной распаковке Samsung
возможны коллизии имён; для выбранных компонентов есть recover_erofs_paths.py.
Новый audit/prepare перезаписывает часть метаданных: выполняйте их осознанно,
когда создаёте новое рабочее дерево, а не как обязательный шаг обычной пересборки.

## Проверки и диагностические образы

В Ubuntu/WSL установите инструменты проверки, затем укажите реальный путь проекта:

~~~bash
sudo apt install erofs-utils secilc
cd /mnt/d/OneUI-8.5-Pacman
ROOT="$PWD" bash scripts/verify_build.sh
ROOT="$PWD" bash scripts/verify_sepolicy.sh
~~~

Если нужны Lunaris rollback и диагностические boot-образы, извлеките полный
Lunaris OTA в отдельную папку и выгрузите его payload прямо в dist/lunaris_rollback:

~~~powershell
python tools/payload_dumper/payload_dumper.py 'D:\Lunaris\payload.bin' --out dist/lunaris_rollback
python scripts/build_lunaris_rollback.py
python scripts/build_diagnostic_boot.py --profile single-shot
~~~

Диагностический boot по умолчанию читает dist/lunaris_rollback/boot.img.
Точная последовательность прошивки и сбора логов описана в FIRST_BOOT.md;
план порта — в PORTING_PLAN.md, разбор найденных проблем — в work/config/FINDINGS-*.md.

## Что хранится в Git

Сохраняются scripts/, src/, work/config/, документация, lock-файл, патчи инструментов
и небольшие JAR-файлы smali. .gitattributes сохраняет байты файлов work/config без
автоматической смены окончаний строк, чтобы не менять записанные SHA-256.
.gitignore исключает прошивки, образы, полные распаковки, сборки, логи, скачанные
инструменты и Python-кэши. Он намеренно не исключает все *.jar, *.so и *.apex.
Исходные снимки экранов остаются локальными и тоже исключены из Git.

Отчёт об очистке: docs/cleanup-report.json. После настройки собственного GitHub remote
можно выполнить git add . и проверить git status перед первым коммитом.
