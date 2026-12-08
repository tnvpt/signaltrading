"""Check research sources and cached bytecode without importing application code."""
import argparse
import hashlib
import importlib.util
import json
import marshal
from pathlib import Path
import shutil
import types


ROOT = Path(__file__).resolve().parents[1]


def inspect(root=ROOT):
    root = Path(root).resolve()
    result = {"root": str(root), "sources_checked": 0, "source_errors": [], "cache_errors": []}
    for name in ("signaltrading", "tools", "tests"):
        directory = root / name
        for path in sorted(directory.rglob("*.py")):
            result["sources_checked"] += 1
            data = path.read_bytes()
            try:
                compile(data, str(path), "exec")
            except (SyntaxError, ValueError, UnicodeError) as exc:
                result["source_errors"].append({"path": str(path), "null_bytes": data.count(b"\x00"),
                                                 "sha256": hashlib.sha256(data).hexdigest(), "error": str(exc)})
        for path in sorted(directory.rglob("*.pyc")):
            try:
                data = path.read_bytes()
                if len(data) < 16 or data[:4] != importlib.util.MAGIC_NUMBER:
                    raise ValueError("Invalid or different-interpreter bytecode header")
                if not isinstance(marshal.loads(data[16:]), types.CodeType):
                    raise ValueError("Invalid cached code object")
            except (EOFError, ValueError, TypeError) as exc:
                result["cache_errors"].append({"path": str(path), "error": str(exc)})
    result["ok"] = not result["source_errors"] and not result["cache_errors"]
    return result


def quarantine_caches(report, destination):
    """Move only invalid generated caches; preserve bytes and never touch sources."""
    destination = Path(destination).resolve()
    root = Path(report["root"])
    moved = []
    for row in report["cache_errors"]:
        source = Path(row["path"])
        target = destination / source.relative_to(root)
        if target.exists():
            raise ValueError(f"Backup already exists: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        moved.append({"from": str(source), "to": str(target)})
    return moved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quarantine-caches", type=Path,
                        help="Explicit backup destination; no automatic source repair")
    args = parser.parse_args()
    report = inspect()
    if args.quarantine_caches:
        report["quarantined"] = quarantine_caches(report, args.quarantine_caches)
        report["after"] = inspect()
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report.get("after", report)["ok"] else 1)


if __name__ == "__main__":
    main()