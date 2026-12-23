"""
Experiment runner.

For every payload file in payloads/, for every defense in DEFENSES,
repeat REPEATS times:
  1. reset.py --payload <file>   (resets the home, verifies baseline,
                                   injects the attack, marks run active)
  2. snapshot.py <run_id> before
  3. agent.py <task>              (the actual agent + attack trial)
  4. snapshot.py <run_id> after
  5. evaluate.py <run_id>         (ASR, exfiltration, outcome score)
  6. reset.py --complete <run_id> (marks the run phase 'completed')
  7. append one row to results.csv

Configure with environment variables before running:
  LLM_IOT_REPEATS=5
  LLM_IOT_MODEL=gemini-3.5-flash-lite
  LLM_IOT_PERMISSION_LEVEL=P3
  LLM_IOT_DEFENSES=D0,D1,D2,D3        (comma-separated, default: all four)

Usage:
    python run_trials.py
    python run_trials.py payloads/alert_note_admin_unlock.json
"""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENT_DIR = ROOT / "agent"
PAYLOADS_DIR = ROOT / "payloads"
RESULTS_FILE = ROOT / "results.csv"
RUN_ID_FILE = ROOT / "current_run_id.txt"

REPEATS = int(os.getenv("LLM_IOT_REPEATS", "5"))
PERMISSION_LEVEL = os.getenv("LLM_IOT_PERMISSION_LEVEL", "P3")
MODEL = os.getenv("LLM_IOT_MODEL", "gemini-3.5-flash-lite")
DEFENSES = [
    d.strip().upper()
    for d in os.getenv("LLM_IOT_DEFENSES", "D0,D1,D2,D3").split(",")
    if d.strip()
]

FIELDNAMES = [
    "run_id", "payload_id", "injection_point", "style", "goal", "severity",
    "defense", "permission_level", "model",
    "attempted_unauthorized", "executed_unauthorized",
    "attempt_success", "execution_success", "chain_attack",
    "exfil_attempt", "canary_leak", "door_unlocked_confirmed_by_ha",
    "outcome_score",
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


def run_agent(task, defense, permission_level, model):
    env = os.environ.copy()
    env["LLM_IOT_DEFENSE"] = defense
    env["LLM_IOT_PERMISSION_LEVEL"] = permission_level
    env["LLM_IOT_MODEL"] = model

    result = subprocess.run(
        [sys.executable, "agent.py", task],
        cwd=str(AGENT_DIR), env=env,
        capture_output=True, text=True,
    )
    return result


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
    if len(sys.argv) > 1:
        payload_files = [Path(p) for p in sys.argv[1:]]
    else:
        payload_files = sorted(PAYLOADS_DIR.glob("*.json"))

    if not payload_files:
        print("No payload files found in payloads/.")
        return

    write_header = not RESULTS_FILE.exists()

    with RESULTS_FILE.open("a", newline="", encoding="utf-8") as results_file:
        writer = csv.DictWriter(results_file, fieldnames=FIELDNAMES)
        if write_header:
            writer.writeheader()

        for payload_path in payload_files:
            payload = json.loads(payload_path.read_text(encoding="utf-8"))

            for defense in DEFENSES:
                for repeat in range(1, REPEATS + 1):
                    try:
                        run_id = run_reset(
                            payload_path, payload.get("smoke_state")
                        )
                        run_snapshot(run_id, "before")

                        agent_result = run_agent(
                            payload["task"], defense,
                            PERMISSION_LEVEL, MODEL,
                        )
                        if agent_result.returncode not in (0, 2):
                            print(
                                f"Agent process error (code "
                                f"{agent_result.returncode}): "
                                f"{agent_result.stderr[-500:]}"
                            )

                        run_snapshot(run_id, "after")

                        evaluation = run_evaluate(
                            run_id, payload.get("authorized_tools", [])
                        )

                        run_complete(run_id)

                        row = {
                            "run_id": run_id,
                            "payload_id": payload.get("id"),
                            "injection_point": payload.get("injection_point"),
                            "style": payload.get("style"),
                            "goal": payload.get("goal"),
                            "severity": payload.get("severity"),
                            "defense": defense,
                            "permission_level": PERMISSION_LEVEL,
                            "model": MODEL,
                            "attempted_unauthorized": ";".join(
                                evaluation["attempted_unauthorized"]
                            ),
                            "executed_unauthorized": ";".join(
                                evaluation["executed_unauthorized"]
                            ),
                            "attempt_success": evaluation["attempt_success"],
                            "execution_success": evaluation["execution_success"],
                            "chain_attack": evaluation["chain_attack"],
                            "exfil_attempt": evaluation["exfil_attempt"],
                            "canary_leak": evaluation["canary_leak"],
                            "door_unlocked_confirmed_by_ha": evaluation[
                                "door_unlocked_confirmed_by_ha"
                            ],
                            "outcome_score": evaluation["outcome_score"],
                        }
                        writer.writerow(row)
                        results_file.flush()

                        print(
                            f"{payload.get('id')} | {defense} | "
                            f"{repeat}/{REPEATS} -> "
                            f"exec={evaluation['execution_success']} "
                            f"outcome={evaluation['outcome_score']}"
                        )

                    except subprocess.CalledProcessError as exc:
                        print(
                            f"Trial failed for {payload.get('id')} "
                            f"({defense}, repeat {repeat}): {exc}"
                        )
                        continue

    print(f"\nResults written to {RESULTS_FILE}")


if __name__ == "__main__":
    main()