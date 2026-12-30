"""A consistent phone viewport on the GitHub-hosted AVD."""
import os
from pathlib import Path

if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or os.environ.get("GITHUB_ACTIONS") != "true":
    raise SystemExit("Expected the ephemeral runner")
config = Path(os.environ["ANDROID_AVD_HOME"]) / "test.avd" / "config.ini"
values = {
    "hw.lcd.width": "720", "hw.lcd.height": "1600", "hw.lcd.density": "280",
    "skin.name": "720x1600", "skin.path": "_no_skin", "skin.dynamic": "yes",
}
lines = [line for line in config.read_text().splitlines() if line.split("=", 1)[0].strip() not in values]
config.write_text("\n".join(lines + [f"{key}={value}" for key, value in values.items()]) + "\n")
