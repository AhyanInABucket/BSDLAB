
import json
from pathlib import Path
from datetime import datetime, timezone

from verification import verify_existing_file

ROOT = Path(__file__).resolve().parent.parent

PROOF = "BSDLab/Demo.lean"
OUTPUT = ROOT / "docs" / "research.json"

print("BSD Lab: Starting Lean verification...")

verification = verify_existing_file(
    ROOT,
    PROOF,
    ['BSDLab.rational_point', 'BSDLab.nonsingular_curve'],
    timeout_seconds=180,
)

event = {
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "agent": "Manual demonstration",
    "classification": "demonstration",
}
event.update(verification.event_fields())

if OUTPUT.exists() and OUTPUT.stat().st_size > 0:
    data = json.loads(OUTPUT.read_text())
else:
    data = {"events": []}

data["events"].append(event)

temporary = OUTPUT.with_suffix('.tmp')
temporary.write_text(json.dumps(data, indent=2), encoding='utf-8')
temporary.replace(OUTPUT)

print(verification.output)
print("Verification:", event["status"].upper())
print("Results saved to docs/research.json")
