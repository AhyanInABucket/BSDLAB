
import subprocess
import json
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent

PROOF = "BSDLab/Demo.lean"
OUTPUT = ROOT / "docs" / "research.json"

print("BSD Lab: Starting Lean verification...")

result = subprocess.run(
    ["lake", "env", "lean", PROOF],
    cwd=ROOT,
    capture_output=True,
    text=True,
    timeout=180
)

logs = result.stdout + result.stderr

passed = (
    result.returncode == 0
    and "sorry" not in logs.lower()
)

event = {
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "agent": "Manual demonstration",
    "file": PROOF,
    "status": "passed" if passed else "failed",
    "classification": "demonstration",
    "output": logs
}

if OUTPUT.exists() and OUTPUT.stat().st_size > 0:
    data = json.loads(OUTPUT.read_text())
else:
    data = {"events": []}

data["events"].append(event)

OUTPUT.write_text(json.dumps(data, indent=2))

print(logs)
print("Verification:", event["status"].upper())
print("Results saved to docs/research.json")
