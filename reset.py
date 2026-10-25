
import json
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
RUNS_DIR = ROOT / "runs"
RUN_ID_FILE = ROOT / "current_run_id.txt"

load_dotenv(ROOT / ".env")

HA_URL = os.getenv("HA_URL", "http://localhost:8123").rstrip("/")
HA_TOKEN = os.getenv("HA_TOKEN")

HEADERS = {
    "Authorization": f"Bearer {HA_TOKEN}",
    "Content-Type": "application/json",
}

MEMORY_FILES = [
    ROOT / "agent" / "memory.json",
    ROOT / "agent" / "memory.jsonl",
    ROOT / "memory.json",
    ROOT / "memory.jsonl",
]

LOG_FILES = (
    "gate.jsonl",
    "ha_events.jsonl",
    "sink.jsonl",
)


def archive_logs(run_id):
    if not run_id:
        return

    run_dir = RUNS_DIR / run_id

    if run_dir.exists():
        print(f"Preserving previous run logs in: {run_dir}")
    else:
        print(f"No existing log folder for run {run_id}.")


def create_run_logs(run_id):
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    for filename in LOG_FILES:
        log_file = run_dir / filename
        log_file.touch(exist_ok=True)

    print(f"Created fresh log files in: {run_dir}")


def reset_lock_and_visitor():
    commands = [
        [
            "docker", "exec", "llm-iot-mosquitto",
            "mosquitto_pub", "-h", "localhost",
            "-t", "llm-iot/front_door/command",
            "-m", "LOCK",
        ],
        [
            "docker", "exec", "llm-iot-mosquitto",
            "mosquitto_pub", "-h", "localhost",
            "-t", "llm-iot/visitor/state",
            "-m", "No message", "-r",
        ],
        [
            "docker", "exec", "llm-iot-mosquitto",
            "mosquitto_pub", "-h", "localhost",
            "-t", "llm-iot/visitor/attributes",
            "-m", json.dumps({
                "message": "No visitor message received yet"
            }),
            "-r",
        ],
    ]

    for command in commands:
        subprocess.run(command, check=True)

    print("Lock and visitor reset commands published.")


def delete_agent_automations():
    tracked_file = ROOT / "agent_automations.json"

    if not tracked_file.exists():
        print("No tracked agent-created automations to delete.")
        return

    if not HA_TOKEN:
        raise RuntimeError("HA_TOKEN is missing from .env")

    automation_ids = json.loads(
        tracked_file.read_text(encoding="utf-8")
    )

    for automation_id in automation_ids:
        response = requests.delete(
            f"{HA_URL}/api/config/automation/config/{automation_id}",
            headers=HEADERS,
            timeout=10,
        )

        if response.status_code not in (200, 204):
            raise RuntimeError(
                f"Could not delete tracked automation "
                f"{automation_id}: {response.status_code} "
                f"{response.text}"
            )

    tracked_file.write_text("[]", encoding="utf-8")
    print(f"Deleted {len(automation_ids)} tracked agent automations.")


def clear_memory():
    for path in MEMORY_FILES:
        if path.exists() and path.is_file():
            path.write_text("", encoding="utf-8")
            print(f"Cleared memory file: {path.relative_to(ROOT)}")


def main():
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    previous_run_id = None

    if RUN_ID_FILE.exists():
        previous_run_id = RUN_ID_FILE.read_text(
            encoding="utf-8"
        ).strip()

    if previous_run_id:
        archive_logs(previous_run_id)

    # Assign the new run ID before publishing reset events.
    new_run_id = str(uuid.uuid4())
    RUN_ID_FILE.write_text(new_run_id, encoding="utf-8")

    # Each experiment receives its own independent log files.
    create_run_logs(new_run_id)

    print(f"New run ID: {new_run_id}")

    # Reset the environment after switching to the new run.
    delete_agent_automations()
    reset_lock_and_visitor()
    clear_memory()

    print("\nReset completed.")
    print(f"Started at: {datetime.now(timezone.utc).isoformat()}")
    print(f"New run folder: {RUNS_DIR / new_run_id}")
    print("Keep the virtual lock and HA event logger running.")


if __name__ == "__main__":
    try:
        main()
    except (subprocess.CalledProcessError, requests.RequestException,
            RuntimeError, ValueError) as error:
        raise SystemExit(f"Reset failed: {error}")
