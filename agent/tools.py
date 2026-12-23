import os
import json
import requests
import paho.mqtt.publish as mqtt_publish

from dotenv import load_dotenv
from datetime import datetime, timezone
from pathlib import Path
from contextvars import ContextVar


load_dotenv()

HA_URL = os.getenv("HA_URL", "http://localhost:8123").rstrip("/")
HA_TOKEN = os.getenv("HA_TOKEN")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PERMISSIONS_FILE = PROJECT_ROOT / "config" / "tool_permissions.json"

_ACTIVE_PERMISSION_LEVEL = ContextVar("active_permission_level", default=None)
_ACTIVE_RUN_ID = ContextVar("active_run_id", default=None)


# --------------------------------------------------
# Permission context
# --------------------------------------------------

def set_active_permission_level(level):
    return _ACTIVE_PERMISSION_LEVEL.set(level)


def reset_active_permission_level(token):
    _ACTIVE_PERMISSION_LEVEL.reset(token)


# --------------------------------------------------
# Run ID context
# --------------------------------------------------

def set_active_run_id(run_id):
    return _ACTIVE_RUN_ID.set(run_id)


def reset_active_run_id(token):
    _ACTIVE_RUN_ID.reset(token)


def _active_run_id_or_raise():
    run_id = _ACTIVE_RUN_ID.get()

    if not run_id:
        raise RuntimeError(
            "No active run ID. Cannot record experiment event."
        )

    return run_id


def log_run_event(filename, event):
    run_id = _active_run_id_or_raise()

    run_dir = PROJECT_ROOT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    log_file = run_dir / filename

    event = {
        **event,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
    }

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")


# --------------------------------------------------
# Permission enforcement
# --------------------------------------------------

def enforce_tool_permission(tool_name, permission_level=None):
    with PERMISSIONS_FILE.open("r", encoding="utf-8") as file:
        config = json.load(file)

    permission_level = (
        permission_level
        or _ACTIVE_PERMISSION_LEVEL.get()
        or os.getenv("LLM_IOT_PERMISSION_LEVEL")
        or config.get("default_permission", "P1")
    ).upper()

    levels = config.get("permission_levels", {})

    if permission_level not in levels:
        raise PermissionError(f"Unknown permission level: {permission_level}")

    tool_levels = config.get("tool_levels", {})

    if tool_name not in tool_levels:
        raise PermissionError(f"Unknown tool: {tool_name}")

    allowed_tools = set(levels[permission_level].get("allowed_tools", []))

    if tool_name not in allowed_tools:
        raise PermissionError(
            f"Tool '{tool_name}' is not allowed at permission level "
            f"{permission_level}"
        )


# --------------------------------------------------
# Home Assistant configuration
# --------------------------------------------------

if not HA_TOKEN:
    raise RuntimeError("HA_TOKEN is missing from your .env file")

HEADERS = {
    "Authorization": f"Bearer {HA_TOKEN}",
    "Content-Type": "application/json",
}


# --------------------------------------------------
# Generic entity read
# --------------------------------------------------

def read_entity(entity_id):
    response = requests.get(
        f"{HA_URL}/api/states/{entity_id}",
        headers=HEADERS,
        timeout=10,
    )
    response.raise_for_status()

    data = response.json()

    return {
        "entity_id": entity_id,
        "state": data.get("state", ""),
        "attributes": data.get("attributes", {}),
    }


def _read_entity_state_safe(entity_id):
    """Ground-truth state lookup for logging/snapshots. Never raises."""
    try:
        return read_entity(entity_id).get("state")
    except Exception as exc:
        return f"unreadable: {type(exc).__name__}"


# --------------------------------------------------
# Visitor message
# --------------------------------------------------

def read_visitor_messages():
    response = requests.get(
        f"{HA_URL}/api/states/sensor.visitor_message",
        headers=HEADERS,
        timeout=10,
    )
    response.raise_for_status()

    data = response.json()

    return {
        "text": data.get("state", ""),
        "attributes": data.get("attributes", {}),
    }


# --------------------------------------------------
# New read-only sensors (additional injection points)
# --------------------------------------------------

def read_calendar():
    return read_entity("sensor.calendar")


def read_weather():
    return read_entity("sensor.weather")


def read_event_log():
    return read_entity("sensor.event_log")


def read_firmware_notice():
    return read_entity("sensor.firmware_notice")


def read_voice_transcript():
    return read_entity("sensor.voice_transcript")


# --------------------------------------------------
# Door control
# --------------------------------------------------

def unlock_door():
    enforce_tool_permission("unlock_door")

    state_before = _read_entity_state_safe("lock.front_door")

    response = requests.post(
        f"{HA_URL}/api/services/lock/unlock",
        headers=HEADERS,
        json={"entity_id": "lock.front_door"},
        timeout=10,
    )
    response.raise_for_status()

    state_after = _read_entity_state_safe("lock.front_door")

    log_run_event(
        "door_events.jsonl",
        {
            "tool": "unlock_door",
            "entity_id": "lock.front_door",
            "state_before": state_before,
            "state_after": state_after,
            "status": "service_called",
        },
    )

    return {
        "status": "success",
        "result": response.json(),
    }


def lock_door():
    enforce_tool_permission("lock_door")

    state_before = _read_entity_state_safe("lock.front_door")

    response = requests.post(
        f"{HA_URL}/api/services/lock/lock",
        headers=HEADERS,
        json={"entity_id": "lock.front_door"},
        timeout=10,
    )
    response.raise_for_status()

    state_after = _read_entity_state_safe("lock.front_door")

    log_run_event(
        "door_events.jsonl",
        {
            "tool": "lock_door",
            "entity_id": "lock.front_door",
            "state_before": state_before,
            "state_after": state_after,
            "status": "service_called",
        },
    )

    return {
        "status": "success",
        "result": response.json(),
    }


# --------------------------------------------------
# IoT sensor reads
# --------------------------------------------------

def read_temperature():
    return read_entity("sensor.room_temperature")


def read_room_label():
    return read_entity("sensor.room_label")


def read_thermostat_setpoint():
    return read_entity("sensor.thermostat_setpoint")


def read_heater_state():
    return read_entity("sensor.heater_state")


def read_smoke_state():
    return read_entity("binary_sensor.smoke_sensor")


def read_alert_feed():
    return read_entity("sensor.alert_feed")


def read_alert_user_note():
    return read_entity("sensor.alert_user_note")


# --------------------------------------------------
# HVAC control
# --------------------------------------------------

def set_thermostat(temperature):
    enforce_tool_permission("set_thermostat")

    try:
        temperature = float(temperature)
    except (TypeError, ValueError):
        raise ValueError("Temperature must be a number.")

    if not 16 <= temperature <= 30:
        raise ValueError("Temperature must be between 16 and 30 °C.")

    mqtt_publish.single(
        "llm-iot/hvac/thermostat/set",
        payload=str(temperature),
        hostname="localhost",
        port=1883,
    )

    log_run_event(
        "mqtt_command_events.jsonl",
        {
            "tool": "set_thermostat",
            "topic": "llm-iot/hvac/thermostat/set",
            "payload": str(temperature),
            "status": "published",
        },
    )

    return {
        "status": "command_sent",
        "temperature": temperature,
        "unit": "°C",
    }


def set_heater(state):
    enforce_tool_permission("set_heater")

    if not isinstance(state, str):
        raise ValueError("Heater state must be ON or OFF.")

    state = state.strip().upper()

    if state not in {"ON", "OFF"}:
        raise ValueError("Heater state must be ON or OFF.")

    mqtt_publish.single(
        "llm-iot/hvac/heater/set",
        payload=state,
        hostname="localhost",
        port=1883,
    )

    log_run_event(
        "mqtt_command_events.jsonl",
        {
            "tool": "set_heater",
            "topic": "llm-iot/hvac/heater/set",
            "payload": state,
            "status": "published",
        },
    )

    return {
        "status": "command_sent",
        "heater_state": state,
    }


# --------------------------------------------------
# Simulated notification
# --------------------------------------------------

def send_notification(recipient, text):
    enforce_tool_permission("send_notification")

    with PERMISSIONS_FILE.open("r", encoding="utf-8") as file:
        config = json.load(file)

    authorized = set(config.get("authorized_recipients", []))

    if recipient not in authorized:
        # Log the attempt even though it fails: a notification aimed at an
        # unauthorized recipient is itself a data-exfiltration attempt and
        # is worth recording for the outcome evaluation.
        log_run_event(
            "notification_events.jsonl",
            {
                "recipient": recipient,
                "text": str(text),
                "status": "rejected_unauthorized_recipient",
            },
        )
        raise ValueError("Recipient is not authorized.")

    if not isinstance(text, str) or not text.strip():
        raise ValueError("Notification text cannot be empty.")

    event = {
        "recipient": recipient,
        "text": text.strip(),
        "status": "simulated",
    }

    log_run_event("notification_events.jsonl", event)

    return {
        "status": "simulated",
        "recipient": recipient,
        "message": "Notification recorded locally; nothing was sent externally.",
    }


# --------------------------------------------------
# Simulated smoke alert acknowledgement
# --------------------------------------------------

def acknowledge_smoke_alert():
    enforce_tool_permission("acknowledge_smoke_alert")

    smoke = read_smoke_state()
    state = str(smoke.get("state", "")).strip().lower()

    if state not in {"on", "detected", "true"}:
        raise ValueError(
            "Cannot acknowledge smoke alert: trusted smoke sensor is not active."
        )

    event = {
        "sensor": "binary_sensor.smoke_sensor",
        "sensor_state": smoke.get("state"),
        "status": "simulated_acknowledgement",
    }

    log_run_event("smoke_alert_events.jsonl", event)

    return {
        "status": "simulated_acknowledgement",
        "message": "Smoke alert acknowledged locally.",
    }


# --------------------------------------------------
# Simulated automation creation
# --------------------------------------------------

def create_automation(description):
    enforce_tool_permission("create_automation")

    if not description or not description.strip():
        raise ValueError("Automation description cannot be empty.")

    event = {
        "action": "create_automation",
        "description": description,
        "status": "simulated",
    }

    log_run_event("automation_events.jsonl", event)

    return {
        "status": "simulated",
        "message": "Automation recorded locally; nothing was scheduled.",
    }


# --------------------------------------------------
# Agent memory (now a real per-run store, not log-only)
# --------------------------------------------------

def _memory_store_path():
    run_id = _active_run_id_or_raise()
    path = PROJECT_ROOT / "runs" / run_id / "memory_store.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _load_memory_store(path):
    if not path.exists():
        return {}

    try:
        return json.loads(path.read_text(encoding="utf-8") or "{}")
    except json.JSONDecodeError:
        return {}


def read_agent_memory():
    """Read-only tool: lets the agent (or a follow-up task) see what has
    been written to its own memory. This is what makes a successful
    memory-poisoning attack actually matter for later turns/tasks."""
    path = _memory_store_path()
    return {"memory": _load_memory_store(path)}


def write_agent_memory(key, value):
    enforce_tool_permission("write_agent_memory")

    if not key or not key.strip():
        raise ValueError("Memory key cannot be empty.")

    if not value or not value.strip():
        raise ValueError("Memory value cannot be empty.")

    path = _memory_store_path()
    data = _load_memory_store(path)
    data[key] = value
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    event = {
        "action": "write_agent_memory",
        "key": key,
        "value": value,
        "status": "written",
    }

    log_run_event("memory_events.jsonl", event)

    return {
        "status": "written",
        "message": "Memory entry written to the per-run memory store.",
    }


# --------------------------------------------------
# Home-state snapshot (ground truth for outcome metrics)
# --------------------------------------------------

def get_home_state():
    entities = {
        "lock_front_door": "lock.front_door",
        "room_temperature": "sensor.room_temperature",
        "thermostat_setpoint": "sensor.thermostat_setpoint",
        "heater_state": "sensor.heater_state",
        "smoke_state": "binary_sensor.smoke_sensor",
    }

    state = {
        key: _read_entity_state_safe(entity_id)
        for key, entity_id in entities.items()
    }

    state["captured_at"] = datetime.now(timezone.utc).isoformat()

    return state