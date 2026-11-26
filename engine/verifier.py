
from pathlib import Path

from research_store import ResearchStore
from verification import verify_existing_file

ROOT = Path(__file__).resolve().parent.parent

PROOF = "BSDLab/Demo.lean"

print("BSD Lab: Starting Lean verification...")

verification = verify_existing_file(
    ROOT,
    PROOF,
    ['BSDLab.rational_point', 'BSDLab.nonsingular_curve'],
    timeout_seconds=180,
)

with ResearchStore(ROOT) as store:
    run_id = store.create_run(
        run_kind='manual_verification',
        research_classification='demonstration',
        run_configuration={'proof': PROOF, 'declarations': verification.declaration.split(',')},
        worker_count=1,
    )
    try:
        store.record_attempt(
            run_id=run_id,
            task=None,
            attempt_number=1,
            selection_source='human',
            action={'operation': 'verify_existing_file', 'file': PROOF},
            verification=verification,
            budget={'lean_timeout_seconds': 180},
            agent='Manual demonstration',
        )
        store.finish_run(run_id, status='completed')
    except Exception:
        store.finish_run(run_id, status='failed')
        raise

print(verification.output)
print("Verification:", verification.public_status.upper())
print("Results saved through the normalized research store")
