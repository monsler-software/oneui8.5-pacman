# Recovered components and extraction caveat

## HOME launcher and Settings — resolved

Direct EROFS inode inspection found both core components in `system.img`:

- `/system/priv-app/TouchWizHome_2017/TouchWizHome_2017.apk` —
  `com.sec.android.app.launcher`;
- `/system/priv-app/SecSettings/SecSettings.apk` — `com.android.settings`.

The earlier full extraction stopped at the case-insensitive NTFS collision
between `/system/lib64/libPSI.so` and `/system/lib64/libpsi.so`. As a result, 56
later `priv-app` directories were absent from the extracted tree even though
they existed in EROFS.

The required user-facing and core directories were recovered one by one with
`fsck.erofs --path` and added to `work/port`. The operation is recorded in
`recover-missed-v1.json` and `recover-missed-v1-result.json`.

Nine deliberately excluded directories from the missed tail are Knox,
factory-test, Windows-integration, or AR extras and remain outside the port per
the debloat policy.

The image still cannot be represented faithfully as one extracted directory on
case-insensitive NTFS. Final image generation must resolve the `libPSI.so` /
`libpsi.so` collision in a Linux/case-sensitive staging filesystem or rebuild
from EROFS while applying changes without flattening both names onto NTFS.
