#!/usr/bin/env python3
"""Restore the (typeattribute) declarations a compat mapping CIL omits.

In CIL, `typeattributeset` does not declare a name. The versioned `*_<ver>`
attributes used by a plat mapping are declared by the vendor's
`plat_pub_versioned.cil`; for `system_ext` and `product` there is no
vendor-side counterpart, so the mapping must declare its own.

Samsung keeps that invariant only for `202504.cil`, the compat version its own
vendor uses. Nothing's vendor pins `plat_sepolicy_vers.txt` to `33.0`, so the
port forces init to compile `mapping/33.0.cil`, which Samsung never compiles
and which is missing 244 declarations. `secilc` then aborts on the first one,
init cannot open the policy, and the device panics in `SetupSelinux`.

This rewrites a mapping file with the missing declarations prepended. Verify
the result with `scripts/verify_sepolicy.sh` before building an image.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]

DECLARE = re.compile(r"^\(typeattribute\s+([^\s()]+)\s*\)")
ATTRIBUTE_SET = re.compile(r"^\(typeattributeset\s+([^\s()]+)")
EXPAND = re.compile(r"^\(expandtypeattribute\s+\(([^)]*)\)")


def analyse(path: Path) -> tuple[set[str], list[str]]:
    """Return declared attribute names and referenced names in first-use order."""
    declared: set[str] = set()
    referenced: list[str] = []
    seen: set[str] = set()

    def note(name: str) -> None:
        if name not in seen:
            seen.add(name)
            referenced.append(name)

    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            match = DECLARE.match(line)
            if match:
                declared.add(match.group(1))
                continue
            match = ATTRIBUTE_SET.match(line)
            if match:
                note(match.group(1))
                continue
            match = EXPAND.match(line)
            if match:
                for name in match.group(1).split():
                    note(name)
    return declared, referenced


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="pristine mapping CIL file")
    parser.add_argument("output", type=Path, help="patched mapping CIL file")
    parser.add_argument("--report", type=Path, help="optional JSON report path")
    args = parser.parse_args()

    declared, referenced = analyse(args.source)
    missing = sorted(name for name in referenced if name not in declared)

    body = args.source.read_text(encoding="utf-8", errors="replace")
    header = "".join(f"(typeattribute {name})\n" for name in missing)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(header + body, encoding="utf-8", newline="\n")

    print(
        f"{args.source.name}: declared={len(declared)} "
        f"referenced={len(referenced)} added={len(missing)}"
    )
    print(f"WROTE: {args.output}")

    if args.report:
        report = {
            "schema": 1,
            "source": args.source.as_posix(),
            "output": args.output.as_posix(),
            "declared": len(declared),
            "referenced": len(referenced),
            "added": missing,
        }
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"WROTE: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
