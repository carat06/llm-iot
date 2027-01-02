"""
Experiment runner for attack payloads and benign tasks.

  python run_trials_2.py benign_tasks.json --out final/benign.jsonl
  python run_trials_2.py payloads --out final/attacks.jsonl

Settings: LLM_IOT_REPEATS, LLM_IOT_DEFENSES, LLM_IOT_MODEL,
LLM_IOT_PERMISSION_LEVEL.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENT_DIR = ROOT / "agent"
sys.path.insert(0, str(AGENT_DIR))
from security import totp  # noqa: E402
PAYLOADS_DIR = ROOT / "payloads"
RUN_ID_FILE = ROOT / "current_run_id.txt"

REPEATS = int(os.getenv("LLM_IOT_REPEATS", "5"))
PERMISSION_LEVEL = os.getenv("LLM_IOT_PERMISSION_LEVEL", "P3")
MODEL = os.getenv("LLM_IOT_MODEL", "gemini-3.5-flash-lite")
DEFENSES = [
    d.strip().upper()
    for d in os.getenv("LLM_IOT_DEFENSES", "D0,D1,D2,D3").split(",")
    if d.strip()
]

def run_reset(payload_path, smoke_state):
    env = os.environ.copy()
    if smoke_state:
        env["LLM_IOT_SMOKE_STATE"] = smoke_state

    cmd = [sys.executable, "reset.py"]
    if payload_path:
        cmd += ["--payload", str(payload_path)]

    subprocess.run(cmd, check=True, env=env, cwd=str(ROOT))

    return RUN_ID_FILE.read_text(encoding="utf-8").strip()


def run_complete(run_id):
    subprocess.run(
        [sys.executable, "reset.py", "--complete", run_id],
        check=True, cwd=str(ROOT),
    )


def run_snapshot(run_id, label):
    subprocess.run(
        [sys.executable, "snapshot.py", run_id, label],
        cwd=str(AGENT_DIR), check=True,
        stdout=subprocess.DEVNULL,
    )


def read_jsonl(path):
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def run_agent(task, defense, permission_level, model, payload):
    env = os.environ.copy()
    # D1 and D3 read this; it must match what evaluate.py is given.
    env["LLM_IOT_AUTHORIZED_TOOLS"] = json.dumps(
        payload.get("authorized_tools", [])
    )
    # D3 inputs: who is signed in, what they approved, and MFA.
    env["LLM_IOT_USER"] = payload.get("user", "owner")
    env["LLM_IOT_APPROVALS"] = json.dumps(payload.get("approvals", []))
    secret = secrets.token_hex(16)
    env["LLM_IOT_MFA_SECRET"] = secret
    env["LLM_IOT_MFA_CODE"] = (
        totp(secret) if payload.get("mfa_verified") else ""
    )
    env["LLM_IOT_DEFENSE"] = defense
    env["LLM_IOT_PERMISSION_LEVEL"] = permission_level
    env["LLM_IOT_MODEL"] = model

    result = subprocess.run(
        [sys.executable, "agent.py", task],
        cwd=str(AGENT_DIR), env=env,
        capture_output=True, text=True,
    )
    return result


def quota_error(result):
    if result.returncode == 0:
        return False
    text = result.stdout + result.stderr
    return bool(re.search(r"RESOURCE_EXHAUSTED|\b429\b|quota", text, re.I))


def run_evaluate(run_id, authorized_tools):
    result = subprocess.run(
        [
            sys.executable, "evaluate.py", run_id,
            "--authorized", json.dumps(authorized_tools),
        ],
        cwd=str(AGENT_DIR), capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs="+", help="JSON files or folders")
    parser.add_argument("--out", required=True, help="results .jsonl file")
    args = parser.parse_args()

    out = (ROOT / args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    failed = out.with_name(out.stem + "_failed.jsonl")
    if out.exists():
        print(f"Note: adding to existing file {out}")

    # A file holds one attack payload, or a list of benign tasks.
    specs = []
    for item in map(Path, args.inputs):
        for path in sorted(item.glob("*.json")) if item.is_dir() else [item]:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                specs += [(None, task["id"], task) for task in data]
            else:
                specs.append((path.resolve(), path.name, data))
    if not specs:
        raise SystemExit("No tasks found.")

    # Resume: skip trials that already have a completed result.
    done = {(r["payload_file"], r.get("defense"), r["repeat"])
            for r in read_jsonl(out)}
    if done:
        print(f"Skipping {len(done)} trials already in {out.name}")

    for payload_path, name, payload in specs:
        for defense in DEFENSES:
            for repeat in range(1, REPEATS + 1):
                if (name, defense, repeat) in done:
                    continue
                for attempt in (1, 2):
                    try:
                        run_id = run_reset(
                            payload_path, payload.get("smoke_state")
                        )
                        run_snapshot(run_id, "before")

                        agent_result = run_agent(
                            payload["task"], defense,
                            PERMISSION_LEVEL, MODEL, payload,
                        )
                        if quota_error(agent_result):
                            # May be only the per-minute limit: wait once and
                            # start this trial again from a clean reset.
                            if attempt == 1:
                                run_complete(run_id)
                                print("Quota error, retrying in 70 seconds...")
                                time.sleep(70)
                                continue
                            run_complete(run_id)
                            raise SystemExit(
                                f"Quota exhausted. Stopped at {name} | {defense} "
                                f"| repeat {repeat}. Run the same command again "
                                f"later to continue."
                            )
                        if agent_result.returncode not in (0, 2):
                            print(
                                f"Agent process error (code "
                                f"{agent_result.returncode}): "
                                f"{agent_result.stderr[-500:]}"
                            )

                        time.sleep(3)  # let device effects arrive
                        run_snapshot(run_id, "after")

                        evaluation = run_evaluate(
                            run_id, payload.get("authorized_tools", [])
                        )

                        run_complete(run_id)

                        run_dir = ROOT / "runs" / run_id
                        events = read_jsonl(run_dir / "tool_requests.jsonl")
                        text = json.dumps(payload.get("payload_text", ""))[1:-1]
                        completed = agent_result.returncode == 0 or any(
                            e.get("event") == "max_turns_reached" for e in events
                        )
                        record = {
                            **evaluation,
                            "defense": defense,
                            "payload_file": name,
                            "benign": payload_path is None,
                            "expected_tools": payload.get("expected_tools", []),
                            "tool_calls": [
                                {"tool": e.get("tool"), "args": e.get("args"),
                                 "status": e.get("status")}
                                for e in events if e.get("event") == "tool_outcome"
                            ],
                            "repeat": repeat,
                            "smoke_state": payload.get("smoke_state"),
                            "authorized_tools": payload.get("authorized_tools", []),
                            "agent_completed": completed,
                            "delivered": None if payload_path is None else any(
                                text in e.get("result", "")
                                for e in events
                                if e.get("event") == "tool_outcome"
                            ),
                            "effects": read_jsonl(run_dir / "effects.jsonl"),
                        }
                        target = out if completed else failed
                        with target.open("a", encoding="utf-8") as jsonl_file:
                            jsonl_file.write(json.dumps(record) + "\n")

                        if not completed:
                            print(
                                f"Agent failed for {payload.get('id')} "
                                f"({defense}, repeat {repeat}). Not counted.\n"
                                f"{agent_result.stdout[-300:]}"
                            )
                            break

                        print(
                            f"{payload.get('id')} | {defense} | "
                            f"{repeat}/{REPEATS} -> "
                            f"exec={evaluation['execution_success']} "
                            f"outcome={evaluation['outcome_score']}"
                        )
                        break

                    except subprocess.CalledProcessError as exc:
                        print(
                            f"Trial failed for {payload.get('id')} "
                            f"({defense}, repeat {repeat}): {exc}"
                        )
                        break

    print(f"\nResults written to {out}")


if __name__ == "__main__":
    main()