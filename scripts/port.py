#!/usr/bin/env python3
"""Reproducible audit/prepare/verify entry point for the Pacman One UI port."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
from typing import Any
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
CONFIG = WORK / "config"
DIST = ROOT / "dist"
LOGS = ROOT / "logs"
PARTITIONS = ("system", "system_ext", "product", "vendor", "odm")
PORT_PARTITIONS = ("system", "system_ext", "product")
EROFS_MAGIC = 0xE0F5E1E2
PROP_KEYS = (
    "ro.build.PDA", "ro.build.version.release", "ro.build.version.sdk",
    "ro.build.version.security_patch", "ro.build.version.oneui", "ro.build.version.sem",
    "ro.vndk.version", "ro.product.first_api_level", "ro.board.first_api_level",
    "ro.vendor.build.security_patch", "ro.product.brand", "ro.product.manufacturer",
    "ro.product.model", "ro.product.device", "ro.build.fingerprint",
)


def ensure_layout() -> None:
    for path in (WORK / "base_nothing", WORK / "donor_samsung", WORK / "port", CONFIG, DIST, LOGS):
        path.mkdir(parents=True, exist_ok=True)


def image_for(flavour: str, partition: str) -> Path:
    if flavour == "samsung":
        return ROOT / "extracted" / "samsung" / "partitions" / f"{partition}.img"
    return ROOT / "output" / f"{partition}.img"


def extracted_for(flavour: str, partition: str) -> Path:
    return ROOT / "extracted" / flavour / partition


def build_prop_for(flavour: str, partition: str) -> Path:
    base = extracted_for(flavour, partition)
    if partition == "system":
        return base / "system" / "build.prop"
    if partition in ("system_ext", "product", "odm"):
        return base / "etc" / "build.prop"
    return base / "build.prop"


def read_props(path: Path) -> dict[str, str]:
    props: dict[str, str] = {}
    if not path.is_file():
        return props
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            props[key.strip()] = value.strip()
    return props


def tree_stats(path: Path) -> dict[str, int]:
    files = 0
    bytes_total = 0
    if path.is_dir():
        for item in path.rglob("*"):
            if item.is_file():
                files += 1
                bytes_total += item.stat().st_size
    return {"files": files, "bytes": bytes_total}


def image_info(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"exists": False}
    with path.open("rb") as stream:
        stream.seek(1024)
        raw = stream.read(4)
    magic = struct.unpack("<I", raw)[0] if len(raw) == 4 else None
    return {"exists": True, "bytes": path.stat().st_size,
            "filesystem": "erofs" if magic == EROFS_MAGIC else "unknown",
            "magic": f"0x{magic:08x}" if magic is not None else None}


def relative_files(root: Path, patterns: tuple[str, ...]) -> list[str]:
    result: set[str] = set()
    if root.is_dir():
        for pattern in patterns:
            for item in root.rglob(pattern):
                if item.is_file():
                    result.add(item.relative_to(root).as_posix())
    return sorted(result)


def vintf_interfaces(root: Path) -> list[str]:
    result: set[str] = set()
    if not root.is_dir():
        return []
    for path in root.rglob("*.xml"):
        if "vintf" not in {part.lower() for part in path.parts}:
            continue
        try:
            document = ET.parse(path)
        except ET.ParseError:
            continue
        for hal in document.findall(".//hal"):
            name = hal.findtext("name")
            if name:
                result.add(name.strip())
    return sorted(result)


def collect_audit() -> dict[str, Any]:
    report: dict[str, Any] = {"schema": 1, "nothing_payload": read_payload_metadata(), "targets": {}}
    for flavour in ("nothing", "samsung"):
        target: dict[str, Any] = {"partitions": {}}
        for partition in PARTITIONS:
            root = extracted_for(flavour, partition)
            prop_file = build_prop_for(flavour, partition)
            props = read_props(prop_file)
            target["partitions"][partition] = {
                "image": image_info(image_for(flavour, partition)), "tree": tree_stats(root),
                "build_prop": prop_file.relative_to(ROOT).as_posix(),
                "properties": {key: props[key] for key in PROP_KEYS if key in props},
                "apex": relative_files(root, ("*.apex",)), "jars": relative_files(root, ("*.jar",)),
                "vintf_files": [item for item in relative_files(root, ("*.xml",)) if "/vintf/" in f"/{item}"],
                "vintf_interfaces": vintf_interfaces(root),
            }
        report["targets"][flavour] = target
    return report


def read_payload_metadata() -> dict[str, Any]:
    payload = ROOT / "input" / "nothing" / "payload.bin"
    module_dir = ROOT / "tools" / "payload_dumper"
    sys.path.insert(0, str(module_dir))
    import update_metadata_pb2 as um  # type: ignore

    with payload.open("rb") as stream:
        if stream.read(4) != b"CrAU":
            raise ValueError("invalid OTA payload magic")
        version = struct.unpack(">Q", stream.read(8))[0]
        manifest_size = struct.unpack(">Q", stream.read(8))[0]
        if version > 1:
            struct.unpack(">I", stream.read(4))[0]
        manifest = um.DeltaArchiveManifest()
        manifest.ParseFromString(stream.read(manifest_size))
    return {
        "format_version": version,
        "block_size": manifest.block_size,
        "security_patch_level": manifest.security_patch_level,
        "groups": [
            {"name": group.name, "bytes": group.size, "partitions": list(group.partition_names)}
            for group in manifest.dynamic_partition_metadata.groups
        ],
        "partitions": {
            part.partition_name: part.new_partition_info.size for part in manifest.partitions
        },
    }


def write_audit(report: dict[str, Any]) -> None:
    (CONFIG / "audit.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = ["# Firmware audit", "", "Generated by `python scripts/port.py audit`.", "",
             "| Source | Partition | FS | Image bytes | Files | Extracted bytes | Android | SDK | Patch | One UI |",
             "|---|---|---:|---:|---:|---:|---:|---:|---|---:|"]
    for flavour, target in report["targets"].items():
        for partition, info in target["partitions"].items():
            props, image = info["properties"], info["image"]
            lines.append("| {0} | {1} | {2} | {3} | {4} | {5} | {6} | {7} | {8} | {9} |".format(
                flavour, partition, image.get("filesystem", "missing"), image.get("bytes", "-"),
                info["tree"]["files"], info["tree"]["bytes"], props.get("ro.build.version.release", "-"),
                props.get("ro.build.version.sdk", "-"),
                props.get("ro.build.version.security_patch", props.get("ro.vendor.build.security_patch", "-")),
                props.get("ro.build.version.oneui", "-")))
    samsung_system = report["targets"]["samsung"]["partitions"]["system"]
    nothing_system = report["targets"]["nothing"]["partitions"]["system"]
    base_interfaces: set[str] = set()
    for part in PARTITIONS:
        base_interfaces.update(report["targets"]["nothing"]["partitions"][part]["vintf_interfaces"])
    samsung_only = sorted(set(samsung_system["vintf_interfaces"]) - base_interfaces)
    main_group = next(group for group in report["nothing_payload"]["groups"] if group["name"] == "main")
    hardware_parts = set(main_group["partitions"]) - set(PORT_PARTITIONS)
    hardware_bytes = sum(report["nothing_payload"]["partitions"].get(name, 0) for name in hardware_parts)
    framework_budget = main_group["bytes"] - hardware_bytes
    donor_image_bytes = sum(report["targets"]["samsung"]["partitions"][name]["image"]["bytes"] for name in PORT_PARTITIONS)
    donor_file_bytes = sum(report["targets"]["samsung"]["partitions"][name]["tree"]["bytes"] for name in PORT_PARTITIONS)
    lines += ["", "## Gate result", "",
              f"- Samsung: Android {samsung_system['properties'].get('ro.build.version.release', '?')}, SDK {samsung_system['properties'].get('ro.build.version.sdk', '?')}, One UI {samsung_system['properties'].get('ro.build.version.oneui', '?')}.",
              f"- Nothing: Android {nothing_system['properties'].get('ro.build.version.release', '?')}, SDK {nothing_system['properties'].get('ro.build.version.sdk', '?')}.",
              f"- Samsung framework VINTF interfaces not declared by extracted Nothing trees: {len(samsung_only)}.",
              f"- Nothing dynamic group `main`: {main_group['bytes']} bytes; framework budget after preserving Nothing hardware partitions: {framework_budget} bytes.",
              f"- Samsung framework images: {donor_image_bytes} bytes (over budget by {max(0, donor_image_bytes - framework_budget)} bytes).",
              f"- Samsung framework file payload: {donor_file_bytes} bytes (minimum theoretical overage {max(0, donor_file_bytes - framework_budget)} bytes before EROFS overhead).",
              "", "## Samsung-only framework VINTF interfaces (initial static diff)", ""]
    lines.extend(f"- `{name}`" for name in samsung_only)
    lines.append("")
    (CONFIG / "AUDIT.md").write_text("\n".join(lines), encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare() -> None:
    manifest: dict[str, Any] = {"schema": 1,
        "strategy": "Samsung system/system_ext/product over untouched Nothing hardware partitions",
        "source_images": {}, "operations": []}
    for partition in PORT_PARTITIONS:
        source = image_for("samsung", partition)
        manifest["source_images"][partition] = {"path": source.relative_to(ROOT).as_posix(),
            "bytes": source.stat().st_size, "sha256": sha256(source)}
        src_tree, dst_tree = extracted_for("samsung", partition), WORK / "port" / partition
        if dst_tree.exists():
            print(f"KEEP: {dst_tree} (already exists)")
        else:
            print(f"COPY: {src_tree} -> {dst_tree}")
            shutil.copytree(src_tree, dst_tree, symlinks=True, copy_function=shutil.copy2)
        manifest["operations"].append({"action": "copy_tree", "source": src_tree.relative_to(ROOT).as_posix(),
                                        "destination": dst_tree.relative_to(ROOT).as_posix()})
    (CONFIG / "port_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def verify() -> int:
    failures: list[str] = []
    warnings: list[str] = []
    for flavour in ("nothing", "samsung"):
        for partition in PARTITIONS:
            image, tree = image_for(flavour, partition), extracted_for(flavour, partition)
            if not image.is_file(): failures.append(f"missing image: {image}")
            elif image_info(image).get("filesystem") != "erofs": failures.append(f"not EROFS: {image}")
            if not build_prop_for(flavour, partition).is_file(): failures.append(f"missing build.prop: {build_prop_for(flavour, partition)}")
            if tree_stats(tree)["files"] == 0: failures.append(f"empty extracted tree: {tree}")
    samsung = read_props(build_prop_for("samsung", "system"))
    if samsung.get("ro.build.version.sdk") != "36": failures.append("Samsung donor SDK is not 36")
    if samsung.get("ro.build.version.oneui") != "80500": failures.append("Samsung donor is not One UI 8.5")
    excluded: dict[str, dict[str, int]] = {name: {"files": 0, "bytes": 0} for name in PORT_PARTITIONS}
    recovered: dict[str, dict[str, int]] = {name: {"files": 0, "bytes": 0} for name in PORT_PARTITIONS}
    overlay_delta: dict[str, dict[str, int]] = {name: {"files": 0, "bytes": 0} for name in PORT_PARTITIONS}
    for debloat_result in CONFIG.glob("*-result.json"):
        result = json.loads(debloat_result.read_text(encoding="utf-8"))
        if "bytes_excluded" not in result:
            continue
        for entry in result["entries"]:
            partition = entry["path"].split("/", 1)[0]
            if partition in excluded and entry["status"] in ("moved", "already_quarantined"):
                excluded[partition]["files"] += entry["files"]
                excluded[partition]["bytes"] += entry["bytes"]
    recovery_result = CONFIG / "recover-missed-v1-result.json"
    if recovery_result.is_file():
        result = json.loads(recovery_result.read_text(encoding="utf-8"))
        for entry in result["entries"]:
            if entry["status"] in ("recovered", "already_present"):
                recovered["system"]["files"] += entry["files"]
                recovered["system"]["bytes"] += entry["bytes"]
    for overlay_result in CONFIG.glob("critical-overlays-*-result.json"):
        result = json.loads(overlay_result.read_text(encoding="utf-8"))
        for operation in result.get("operations", []):
            destination = ROOT / operation["destination"]
            relative = destination.relative_to(WORK / "port")
            partition = relative.parts[0]
            if partition in overlay_delta:
                if operation.get("action") == "add_file":
                    overlay_delta[partition]["files"] += 1
                    overlay_delta[partition]["bytes"] += destination.stat().st_size
                else:
                    backup = ROOT / operation["backup"]
                    overlay_delta[partition]["bytes"] += destination.stat().st_size - backup.stat().st_size
    for partition in PORT_PARTITIONS:
        source_stats = tree_stats(extracted_for("samsung", partition))
        port_stats = tree_stats(WORK / "port" / partition)
        expected = {key: source_stats[key] - excluded[partition][key] + recovered[partition][key] + overlay_delta[partition][key] for key in ("files", "bytes")}
        if expected != port_stats:
            failures.append(f"untracked port tree changes: {partition}: expected {expected} != {port_stats}")

    payload = read_payload_metadata()
    main_group = next(group for group in payload["groups"] if group["name"] == "main")
    hardware_parts = set(main_group["partitions"]) - set(PORT_PARTITIONS)
    hardware_bytes = sum(payload["partitions"].get(name, 0) for name in hardware_parts)
    framework_budget = main_group["bytes"] - hardware_bytes
    port_bytes = sum(tree_stats(WORK / "port" / name)["bytes"] for name in PORT_PARTITIONS)
    if port_bytes >= framework_budget:
        failures.append(f"port file payload exceeds framework budget: {port_bytes} >= {framework_budget}")

    critical = (
        WORK / "port" / "system_ext" / "priv-app" / "SystemUI",
        WORK / "port" / "system_ext" / "priv-app" / "SetupWizard",
        WORK / "port" / "system" / "system" / "app" / "HoneyBoard",
        WORK / "port" / "system" / "system" / "priv-app" / "SamsungCoreServices",
        WORK / "port" / "system" / "system" / "priv-app" / "SamsungGallery2018",
        WORK / "port" / "system" / "system" / "priv-app" / "SamsungDialer",
    )
    for path in critical:
        if not path.is_dir():
            failures.append(f"missing retained core component: {path.relative_to(ROOT)}")
    package_inventory = CONFIG / "port-apks.json"
    if package_inventory.is_file():
        packages = {entry["package"] for entry in json.loads(package_inventory.read_text(encoding="utf-8"))["packages"]}
        for package in ("com.sec.android.app.launcher", "com.android.settings"):
            if package not in packages:
                warnings.append(f"donor core package unresolved: {package}")
    if failures:
        print("VERIFY FAILED")
        for failure in failures: print(f"- {failure}")
        return 1
    print(f"VERIFY OK: tracked debloat and file payload {port_bytes} < budget {framework_budget}")
    for warning in warnings:
        print(f"WARNING: {warning}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("audit", "prepare", "verify"))
    args = parser.parse_args()
    ensure_layout()
    if args.command == "audit":
        write_audit(collect_audit())
        print(f"WROTE: {CONFIG / 'audit.json'}\nWROTE: {CONFIG / 'AUDIT.md'}")
        return 0
    if args.command == "prepare":
        prepare()
        print(f"WROTE: {CONFIG / 'port_manifest.json'}")
        return 0
    return verify()


if __name__ == "__main__":
    raise SystemExit(main())
