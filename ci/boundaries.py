"""Fail on cross-product references and on unreviewed deployment surfaces."""
from pathlib import Path
import re
import subprocess

files = subprocess.check_output(["git", "ls-files", "-z"]).decode().strip("\0").split("\0")
# Construct the denylist from token pairs so its source can be checked too.
forbidden = ["personal" + r"[ _-]?hub", r"\bP" + r"H\b", "p" + "hbackup",
             "hub" + "context", "hub" + "module", ":feature" + ":", ":contracts" + ":"]
legacy = re.compile("|".join(forbidden), re.I)
for sentinel in ("personal" + "Hub", "P" + "H", ":feature" + ":", "hub" + "Context"):
    if not legacy.search(sentinel):
        raise SystemExit("Broken namespace rule")
for name in files:
    path = Path(name)
    if path.suffix in {".apk", ".aab", ".age", ".db", ".sqlite", ".key", ".jks", ".log"}:
        raise SystemExit(f"Unexpected data in {path}")
    if name.startswith("third_party/") or path.suffix == ".jar":
        continue
    text = path.read_text()
    if legacy.search(name + "\n" + text):
        raise SystemExit(f"Foreign namespace in {name}")
    if name.startswith(("settings-ui/", "storage/", "backup/", "personal/", "app-template/")):
        if re.search(r"com\.gernalix\.(?!common\b|personal\b|qa\b)|:apps:|:qa\b|org\.example\.client", text):
            raise SystemExit(f"Product coupled to library in {name}")
        if re.search(r"(?i)\b(?:finance_|bank_|ledger_|contacts_|shipment_)", text):
            raise SystemExit(f"Product schema in {name}")
    if path.suffix == ".kt" and "src/main/" in name:
        if "AppCompatDelegate.setDefaultNightMode" in text or "MODE_NIGHT_" in text:
            raise SystemExit("A device preference must supply the theme")
clients = [dict(line.split("=", 1) for line in p.read_text().splitlines() if "=" in line)
           for p in Path("apps").glob("*/product.properties")]
for key in ("id", "name", "color"):
    if len(clients) != 2 or len({app[key] for app in clients}) != 2:
        raise SystemExit(f"Two independent synthetic {key} values required")
for item in ("LICENSE-APACHE", "LICENSE-MIT", "README.md"):
    if not (Path("third_party/kage") / item).stat().st_size:
        raise SystemExit("Missing upstream notice")
print("Verified independent client identities, libraries, namespaces and license notices")
