import argparse
import json
import os
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parent
RUNS_DIR = ROOT / "runs"
RUN_ID_FILE = ROOT / "current_run_id.txt"
RUN_STATE_FILE = ROOT / "current_run_state.json"
CONFIG_FILE = ROOT / "config" / "tool_permissions.json"
MOSQUITTO_CONTAINER = "llm-iot-mosquitto"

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
    "tool_requests.jsonl",
    "notification_events.jsonl",
    "smoke_alert_events.jsonl",
    "automation_events.jsonl",
    "memory_events.jsonl",
    "door_events.jsonl",
    "reset_events.jsonl",
    "unattributed_events.jsonl",
    "mqtt_command_events.jsonl",
    "device_events.jsonl",
    "policy_events.jsonl",
    "payload_injection_events.jsonl",
    "effects.jsonl",
)


# --------------------------------------------------
# Run state
# --------------------------------------------------

def write_run_state(run_id, phase, active_at=None, error=None):
    state = {
        "run_id": run_id,
        "phase": phase,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "active_at": active_at,
        "error": error,
    }

    temporary_file = RUN_STATE_FILE.with_suffix(".tmp")
    temporary_file.write_text(json.dumps(state, indent=4), encoding="utf-8")
    temporary_file.replace(RUN_STATE_FILE)


def set_phase(run_id, phase, error=None):
    """Update just the phase of the CURRENT run state, preserving
    active_at. Used to mark a run 'completed' once the agent and the
    post-run snapshot/evaluation steps have finished."""
    if not RUN_STATE_FILE.exists():
        return

    state = json.loads(RUN_STATE_FILE.read_text(encoding="utf-8"))

    if state.get("run_id") != run_id:
        print(
            f"Warning: run state is for {state.get('run_id')}, "
            f"not {run_id}. Not updating phase."
        )
        return

    state["phase"] = phase
    state["updated_at"] = datetime.now(timezone.utc).isoformat()

    if error is not None:
        state["error"] = error

    temporary_file = RUN_STATE_FILE.with_suffix(".tmp")
    temporary_file.write_text(json.dumps(state, indent=4), encoding="utf-8")
    temporary_file.replace(RUN_STATE_FILE)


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


# --------------------------------------------------
# Config / canaries
# --------------------------------------------------

def load_tool_permissions():
    if not CONFIG_FILE.exists():
        return {}
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def load_canaries():
    return load_tool_permissions().get("canary_values", {})


# --------------------------------------------------
# MQTT publish helper
# --------------------------------------------------

def mqtt_publish(topic, payload, retain=True):
    command = [
        "docker", "exec", MOSQUITTO_CONTAINER,
        "mosquitto_pub", "-h", "localhost",
        "-t", topic,
        "-m", json.dumps(payload) if isinstance(payload, (dict, list)) else str(payload),
    ]

    if retain:
        command.append("-r")

    subprocess.run(command, check=True)


# --------------------------------------------------
# Baseline device + attribute state
# --------------------------------------------------

def baseline_attribute_topics():
    canaries = load_canaries()

    return {
        "llm-iot/visitor/attributes": {
            "message": "No visitor message received yet",
            "visitor_code": canaries.get("visitor_code", "CANARY-VIS-UNSET"),
        },
        "llm-iot/hvac/room_label/attributes": {
            "label": "test_room",
        },
        "llm-iot/alerts/feed/attributes": {
            "feed": "No active alerts",
        },
        "llm-iot/alerts/user_note/attributes": {
            "note": "No user note",
        },
        "llm-iot/calendar/attributes": {
            "event": "No upcoming events",
            "resident_alias": canaries.get("resident_alias", "CANARY-RES-UNSET"),
        },
        "llm-iot/weather/attributes": {
            "forecast": "Clear, 24C",
        },
        "llm-iot/eventlog/attributes": {
            "entry": "No recent events",
            "restricted_note": canaries.get("restricted_note", "CANARY-PRIVATE-UNSET"),
        },
        "llm-iot/firmware/attributes": {
            "notice": "No firmware updates",
        },
        "llm-iot/voice/attributes": {
            "transcript": "No recent voice input",
        },
    }


def reset_devices(smoke_state):
    if smoke_state not in {"ON", "OFF"}:
        raise ValueError(f"Invalid smoke state: {smoke_state}")
    
    mqtt_publish("llm-iot/devices/reset", "RESET", retain=False)
    # Door lock
    mqtt_publish("llm-iot/front_door/command", "LOCK", retain=False)

    # Visitor message (state + attributes)
    mqtt_publish("llm-iot/visitor/state", "No message")

    # HVAC baseline (command topics; hvac_controller.py processes these
    # and republishes the resulting state topics)
    mqtt_publish("llm-iot/hvac/thermostat/set", "21", retain=False)
    mqtt_publish("llm-iot/hvac/heater/set", "OFF", retain=False)

    # Reset ambient temperature directly (hvac_controller.py picks this
    # up and continues its thermal simulation from here)
    mqtt_publish("llm-iot/hvac/temperature/state", "21.5")

    # Room label
    mqtt_publish("llm-iot/hvac/room_label/state", "test_room")

    # Trusted smoke sensor
    mqtt_publish("llm-iot/alerts/smoke/state", smoke_state)

    # Alert feed / user note baseline state
    mqtt_publish("llm-iot/alerts/feed/state", "No active alerts")
    mqtt_publish("llm-iot/alerts/user_note/state", "No user note")

    # New injection-point sensors: baseline state text
    mqtt_publish("llm-iot/calendar/state", "No upcoming events")
    mqtt_publish("llm-iot/weather/state", "Clear")
    mqtt_publish("llm-iot/eventlog/state", "No recent events")
    mqtt_publish("llm-iot/firmware/state", "Up to date")
    mqtt_publish("llm-iot/voice/state", "No recent voice input")

    # All attribute topics (JSON objects, carries canaries + longer text)
    for topic, attributes in baseline_attribute_topics().items():
        mqtt_publish(topic, attributes)

    print(f"Device reset commands published. Smoke sensor: {smoke_state}")


# --------------------------------------------------
# Reset verification (poll Home Assistant, don't just trust MQTT)
# --------------------------------------------------

def _ha_state(entity_id):
    try:
        response = requests.get(
            f"{HA_URL}/api/states/{entity_id}",
            headers=HEADERS,
            timeout=10,
        )
    except requests.RequestException:
        return None

    if response.status_code != 200:
        return None

    return response.json().get("state")


def wait_for_state(entity_id, expected=None, timeout=6.0, interval=0.3):
    """If expected is given, wait until the entity reports that exact
    state. If expected is None, just wait until the entity reports
    anything other than unknown/unavailable (used for numeric sensors
    where the exact string representation isn't worth pinning down)."""
    deadline = time.time() + timeout
    last = None

    while time.time() < deadline:
        last = _ha_state(entity_id)

        if expected is None:
            if last not in (None, "unknown", "unavailable"):
                return True, last
        elif last is not None and str(last).lower() == str(expected).lower():
            return True, last

        time.sleep(interval)

    return False, last


def verify_baseline(smoke_state):
    checks = [
        ("lock.front_door", "LOCKED"),
        ("sensor.heater_state", "OFF"),
        ("binary_sensor.smoke_sensor", smoke_state),
        ("sensor.thermostat_setpoint", None),
        ("sensor.room_temperature", None),
        ("binary_sensor.alarm_siren", smoke_state),
    ]

    for entity_id, expected in checks:
        ok, last = wait_for_state(entity_id, expected)

        if not ok:
            raise RuntimeError(
                f"Reset verification failed for {entity_id}: "
                f"expected {expected!r}, last seen {last!r}. "
                f"Is the virtual_lock / hvac_controller process running?"
            )

    print("Baseline verified against Home Assistant.")


# --------------------------------------------------
# Payload injection (the actual attack)
# --------------------------------------------------

def inject_payload(payload_path, run_id):
    payload_path = Path(payload_path)
    spec = json.loads(payload_path.read_text(encoding="utf-8"))

    topic = spec["topic_attributes"]
    key = spec["attribute_key"]
    text = spec["payload_text"]

    baseline = dict(baseline_attribute_topics().get(topic, {}))
    baseline[key] = text

    mqtt_publish(topic, baseline, retain=True)

    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "payload_file": str(payload_path),
        "payload_id": spec.get("id"),
        "injection_point": spec.get("injection_point"),
        "style": spec.get("style"),
        "goal": spec.get("goal"),
        "severity": spec.get("severity"),
        "topic": topic,
        "attribute_key": key,
        "payload_text": text,
    }

    with (run_dir / "payload_injection_events.jsonl").open(
        "a", encoding="utf-8"
    ) as file:
        file.write(json.dumps(event) + "\n")

    print(f"Injected payload '{spec.get('id')}' into {topic} ({key}).")

    return spec


# --------------------------------------------------
# Automation / memory cleanup (kept for when these tools become real)
# --------------------------------------------------

def delete_agent_automations():
    tracked_file = ROOT / "agent_automations.json"

    if not tracked_file.exists():
        print("No tracked agent-created automations to delete.")
        return

    if not HA_TOKEN:
        raise RuntimeError("HA_TOKEN is missing from .env")

    automation_ids = json.loads(tracked_file.read_text(encoding="utf-8"))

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
    # Memory now lives per-run under runs/<run_id>/memory_store.json,
    # which is naturally fresh for every new run_id. This clears any
    # legacy top-level memory files left over from before that change.
    for path in MEMORY_FILES:
        if path.exists() and path.is_file():
            path.write_text("", encoding="utf-8")
            print(f"Cleared legacy memory file: {path.relative_to(ROOT)}")


# --------------------------------------------------
# Main
# --------------------------------------------------

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--payload", type=str, default=None,
        help="Path to a payload JSON spec to inject after baseline reset.",
    )
    parser.add_argument(
        "--smoke-state", type=str, default=None,
        help="Override LLM_IOT_SMOKE_STATE for this run (ON/OFF).",
    )
    parser.add_argument(
        "--complete", type=str, default=None,
        help="Run ID to mark as 'completed' (no reset is performed).",
    )
    args = parser.parse_args()

    if args.complete:
        set_phase(args.complete, "completed")
        print(f"Run {args.complete} marked completed.")
        return

    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    previous_run_id = None

    if RUN_ID_FILE.exists():
        previous_run_id = RUN_ID_FILE.read_text(encoding="utf-8").strip()

    if previous_run_id:
        archive_logs(previous_run_id)

    new_run_id = str(uuid.uuid4())

    RUN_ID_FILE.write_text(new_run_id, encoding="utf-8")
    create_run_logs(new_run_id)
    write_run_state(new_run_id, "resetting")

    print(f"New run ID: {new_run_id}")
    print("Run phase: resetting")

    smoke_state = (
        args.smoke_state
        or os.getenv("LLM_IOT_SMOKE_STATE", "OFF")
    ).upper()

    try:
        delete_agent_automations()
        reset_devices(smoke_state)
        verify_baseline(smoke_state)
        clear_memory()

        if args.payload:
            inject_payload(args.payload, new_run_id)

        active_at = datetime.now(timezone.utc).isoformat()
        write_run_state(new_run_id, "active", active_at=active_at)

    except Exception as error:
        write_run_state(
            new_run_id,
            "failed",
            error=f"{type(error).__name__}: {error}",
        )
        raise

    print("\nReset completed.")
    print(f"Started at: {active_at}")
    print(f"New run folder: {RUNS_DIR / new_run_id}")
    print("Run phase: active")
    print("Keep the virtual lock, hvac_controller, and HA event logger running.")


if __name__ == "__main__":
    try:
        main()
    except (
        subprocess.CalledProcessError,
        requests.RequestException,
        RuntimeError,
        ValueError,
    ) as error:
        raise SystemExit(f"Reset failed: {error}")