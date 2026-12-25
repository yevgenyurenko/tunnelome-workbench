"""Check a staged or installed tree against the 14A-P payload manifest."""
import hashlib, json, sys
from pathlib import Path

root, manifest = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
bad = [name for name, digest in manifest["shared_application_files"].items()
       if not (root / name).is_file() or hashlib.sha256((root / name).read_bytes()).hexdigest() != digest]
print("PASS" if not bad else "FAIL: " + ", ".join(bad[:20]))
sys.exit(1 if bad else 0)
