"""Check the project inputs and optionally restore matching local PDS-generated IP."""
import argparse
from pathlib import Path
import hashlib
import json
import re

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "HDMI_IN_DDR3_HDMI_OUT.pds"


def check_sources():
    pds = PROJECT.read_text(encoding="utf-8")
    inputs = re.findall(r'\(_file "(source/[^"]+\.v|[^"]+\.fdc)"', pds)
    inputs += re.findall(r'\(_ip "([^"]+\.idf)"', pds)
    seen = set()
    while inputs:
        name = inputs.pop()
        if name in seen:
            continue
        seen.add(name)
        path = ROOT / name
        if not path.is_file():
            raise FileNotFoundError(name)
        if path.suffix == ".v":
            for match in re.findall(rb'`include\s+"([^"]+)"', path.read_bytes()):
                part = match.decode()
                for base in (path.parent, ROOT, ROOT / "source/rtl"):
                    if (base / part).is_file():
                        inputs.append((base / part).relative_to(ROOT).as_posix())
                        break
                else:
                    raise FileNotFoundError(part)
    for i in range(4):
        rom = ROOT / f"source/rtl/fused/wide_bank{i}.hex"
        if len(rom.read_bytes().splitlines()) != 1024:
            raise ValueError(rom)
    print(f"Checked {len(seen)} design inputs and 4 ROM banks.")
    return set(re.findall(r'\(_ip_source_item "([^"]+)"', pds))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-project", type=Path, help="Local original DistortCorrect project directory")
    parser.add_argument("--restore", action="store_true", help="Copy only missing verified IP files")
    args = parser.parse_args()
    if args.restore and not args.from_project:
        parser.error("--restore requires --from-project")
    required = check_sources()
    manifest = json.loads((ROOT / "ip-manifest.json").read_text())
    if not required.issubset(manifest):
        raise ValueError("IP source manifest is incomplete")
    if not args.from_project:
        missing = [p for p in required if not (ROOT / p).is_file()]
        print(f"PDS IP source files absent locally: {len(missing)} / {len(required)}")
        return
    pending = []
    for name, expected in manifest.items():
        src, dst = args.from_project / name, ROOT / name
        if not dst.resolve().is_relative_to((ROOT / "ipcore").resolve()) or dst.suffix not in (".v", ".vp", ".vhdl"):
            raise ValueError(name)
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Different source version: {name}")
        if dst.exists():
            if dst.read_bytes() != data:
                raise ValueError(f"Local conflict: {name}")
        else:
            pending.append((dst, data))
    print(f"Verified {len(manifest)} IP files against the original build.")
    if args.restore:
        for dst, data in pending:
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("xb") as f:
                f.write(data)
        print(f"Restored {len(pending)} local files. Do not redistribute generated IP.")


if __name__ == "__main__":
    main()
