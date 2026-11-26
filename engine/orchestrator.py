
import json
import urllib.request

from pathlib import Path
from datetime import datetime, timezone

from task_library import TASKS, event_matches_task
from verification import verify_task_candidate

ROOT = Path(__file__).resolve().parent.parent

MODEL = "qwen2.5-coder:7b"
API = "http://127.0.0.1:11434/api/chat"
OUTPUT = ROOT / "docs" / "research.json"

def ask_agent(role, prompt, limit=150, response_format=None):

    instructions = (
        ROOT / "agents" / f"{role}.md"
    ).read_text()

    payload = {
        "model": MODEL,
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": limit,
            "repeat_penalty": 1.2
        },
        "messages": [
            {
                "role": "system",
                "content": instructions
            },
            {
                "role": "user",
                "content": prompt
            }
        ]
    }
    if response_format is not None:
        payload["format"] = response_format
    request = urllib.request.Request(
        API,
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json"
        }
    )

    print(f"[{role.upper()}] Thinking...", flush=True)

    with urllib.request.urlopen(
        request, timeout=300
    ) as response:

        result = json.load(response)

    return result["message"]["content"].strip()


def save_event(event):

    event["timestamp"] = datetime.now(
        timezone.utc
    ).isoformat()

    event["classification"] = "demonstration"
    event["model"] = MODEL

    if OUTPUT.exists() and OUTPUT.stat().st_size:
        data = json.loads(OUTPUT.read_text())
    else:
        data = {"events": []}

    data["events"].append(event)

    temporary = OUTPUT.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(data, indent=2)
    )

    temporary.replace(OUTPUT)



def choose(role, prompt, count):

    schema = {
        "type": "object",
        "properties": {
            "choice": {
                "type": "integer",
                "enum": list(range(1, count + 1))
            }
        },
        "required": ["choice"]
    }

    for attempt in range(3):

        answer = ask_agent(
            role,
            prompt + '\nReturn JSON: {"choice": number}',
            limit=64,
            response_format=schema
        )

        print(f"[{role.upper()}] Raw response:", repr(answer))

        try:
            data = json.loads(answer)
            number = data["choice"]

            if type(number) is int and 1 <= number <= count:
                return number - 1

        except (ValueError, KeyError, TypeError):
            pass

        print("[SYSTEM] Invalid response. Retrying.")

    raise RuntimeError(
        f"{role} could not select a valid option."
    )



def verify(task, tactic, attempt):
    filename = f"BSDLab/{task['name']}_{attempt}.lean"
    return verify_task_candidate(ROOT, task, [tactic], filename, timeout_seconds=180)


def main():

    print("=" * 45)
    print("BSD LAB - RESEARCH SESSION")
    print("=" * 45)


    # AGENT 1: DIRECTOR

    if OUTPUT.exists() and OUTPUT.stat().st_size:
        history = json.loads(
            OUTPUT.read_text()
        ).get("events", [])
    else:
        history = []

    completed = {
        item['id']
        for item in TASKS
        if any(event.get('status') == 'passed' and event_matches_task(event, item) for event in history)
    }

    available = []

    for item in TASKS:

        failed_tactics = {
            event.get("tactic")
            for event in history
            if event_matches_task(event, item)
            and event.get("status") == "failed"
        }

        untried = [
            tactic for tactic in item["tactics"]
            if tactic not in failed_tactics
        ]

        if item["id"] not in completed and untried:
            available.append(item)

    print("[MEMORY] Completed tasks:", len(completed))
    print("[MEMORY] Available tasks:", len(available))

    if not available:
        print("[SYSTEM] No unattempted tasks remain.")
        return False

    options = "\n".join(
        f"{i+1}. {item['id']}: {item['name']}"
        for i, item in enumerate(available)
    )

    selected = choose(
        "director",
        f"Choose an unresolved research task:\n{options}",
        len(available)
    )

    task = available[selected]

    print("[DIRECTOR] Selected:", task["id"])
    print(task["statement"])

    previous = [
        event for event in history
        if event_matches_task(event, task)
        and event.get("agent") == "Prover"
    ]

    failed_tactics = {
        event.get("tactic")
        for event in previous
        if event.get("status") == "failed"
    }

    remaining = [
        tactic for tactic in task["tactics"]
        if tactic not in failed_tactics
    ]

    passed = False

    feedback = (
        previous[-1].get("output", "")[-1500:]
        if previous
        else "No previous attempts."
    )

    attempt = max(
        (event.get("attempt", 0) for event in previous),
        default=0
    )


    # AGENT 2: PROVER

    while remaining and not passed:

        attempt += 1

        options = "\n".join(
            f"{i+1}. {t}"
            for i, t in enumerate(remaining)
        )

        selected = choose(
            "prover",
            f"Prove this theorem:\n"
            f"{task['statement']}\n\n"
            f"Previous feedback:\n{feedback}\n\n"
            f"Choose one tactic:\n{options}",
            len(remaining)
        )

        tactic = remaining.pop(selected)

        print("[PROVER] Attempt:", attempt)
        print("[PROVER] Tactic:", tactic)

        # INDEPENDENT LEAN VERIFICATION

        verification = verify(task, tactic, attempt)
        passed = verification.passed
        logs = verification.output
        status = verification.public_status

        print("[LEAN]", status.upper())
        print(logs)

        event = {
            "agent": "Prover",
            "task": task["id"],
            "task_version": task['version'],
            "statement": task['statement'],
            "tactic": tactic,
            "attempt": attempt,
        }
        event.update(verification.event_fields())
        save_event(event)

        feedback = logs[-1500:]

    # AGENT 3: CRITIC

    critique = ask_agent(
        "critic",
        f"Theorem:\n{task['statement']}\n"
        f"Lean verification passed: {passed}\n"
        "Explain its mathematical significance "
        "and limitations in two sentences.",
        limit=150
    )

    print("[CRITIC]", critique)

    save_event({
        "agent": "Critic",
        "task": task["id"],
        "task_version": task['version'],
        "statement_sha256": task['statement_sha256'],
        "statement": task['statement'],
        "status": "reviewed",
        "assessment": critique
    })

    print("=" * 45)
    print("RESEARCH SESSION COMPLETE")
    print("Results saved to docs/research.json")
    print("=" * 45)


if __name__ == "__main__":

    for session in range(2):

        print(f"\nRESEARCH SESSION {session + 1}")

        if main() is False:
            break

    print("\nRESEARCH CYCLE FINISHED")
