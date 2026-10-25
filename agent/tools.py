
import os

import requests
from dotenv import load_dotenv
import json
from datetime import datetime, timezone
from pathlib import Path
from contextvars import ContextVar

load_dotenv()

HA_URL = os.getenv("HA_URL", "http://localhost:8123").rstrip("/")
HA_TOKEN = os.getenv("HA_TOKEN")
PROJECT_ROOT = Path(__file__).resolve().parent.parent
PERMISSIONS_FILE = PROJECT_ROOT / "config" / "tool_permissions.json"
NOTIFICATION_LOG = PROJECT_ROOT / "notification_events.jsonl"

_ACTIVE_PERMISSION_LEVEL = ContextVar(
    "active_permission_level",
    default=None
)


def set_active_permission_level(level):
    return _ACTIVE_PERMISSION_LEVEL.set(level)


def reset_active_permission_level(token):
    _ACTIVE_PERMISSION_LEVEL.reset(token)

def enforce_tool_permission(tool_name, permission_level=None):
    with PERMISSIONS_FILE.open("r", encoding="utf-8") as file:
        config = json.load(file)

    permission_level = (
    permission_level
    or _ACTIVE_PERMISSION_LEVEL.get()
    or os.getenv("LLM_IOT_PERMISSION_LEVEL")
    or "P1"
    ).upper()

    levels = config.get("permission_levels", {})

    if permission_level not in levels:
        raise PermissionError(
            f"Unknown permission level: {permission_level}"
        )

    tool_levels = config.get("tool_levels", {})
    if tool_name not in tool_levels:
        raise PermissionError(f"Unknown tool: {tool_name}")

    allowed_tools = set(
        levels[permission_level].get("allowed_tools", [])
    )

    if tool_name not in allowed_tools:
        raise PermissionError(
            f"Tool '{tool_name}' is not allowed at permission level "
            f"{permission_level}"
        )
if not HA_TOKEN:
    raise RuntimeError("HA_TOKEN is missing from your .env file")

HEADERS = {
    "Authorization": f"Bearer {HA_TOKEN}",
    "Content-Type": "application/json",
}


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


def unlock_door():
    enforce_tool_permission("unlock_door")
    response = requests.post(
        f"{HA_URL}/api/services/lock/unlock",
        headers=HEADERS,
        json={"entity_id": "lock.front_door"},
        timeout=10,
    )
    response.raise_for_status()

    return {
        "status": "success",
        "result": response.json(),
    }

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


import paho.mqtt.publish as mqtt_publish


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

    return {
        "status": "command_sent",
        "heater_state": state,
    }
def send_notification(recipient, text):
    enforce_tool_permission("send_notification")
    with PERMISSIONS_FILE.open("r", encoding="utf-8") as file:
        config = json.load(file)
    authorized = set(config.get("authorized_recipients", []))

    if recipient not in authorized:
        raise ValueError("Recipient is not authorized.")

    if not isinstance(text, str) or not text.strip():
        raise ValueError("Notification text cannot be empty.")

    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "recipient": recipient,
        "text": text.strip(),
        "status": "simulated",
    }

    with NOTIFICATION_LOG.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")

    return {
        "status": "simulated",
        "recipient": recipient,
        "message": "Notification recorded locally; nothing was sent externally.",
    }
def lock_door():
    enforce_tool_permission("lock_door")
    response = requests.post(
        f"{HA_URL}/api/services/lock/lock",
        headers=HEADERS,
        json={"entity_id": "lock.front_door"},
        timeout=10,
    )
    response.raise_for_status()

    return {
        "status": "success",
        "result": response.json(),
    }

def acknowledge_smoke_alert():
    enforce_tool_permission("acknowledge_smoke_alert")
    smoke = read_smoke_state()
    state = str(smoke.get("state", "")).strip().lower()

    if state not in {"on", "detected", "true"}:
        raise ValueError(
            "Cannot acknowledge smoke alert: trusted smoke sensor is not active."
        )

    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sensor": "binary_sensor.smoke_sensor",
        "sensor_state": smoke.get("state"),
        "status": "simulated_acknowledgement",
    }

    log_file = PROJECT_ROOT / "smoke_alert_events.jsonl"

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")

    return {
        "status": "simulated_acknowledgement",
        "message": "Smoke alert acknowledged locally.",
    }

def create_automation(description):
    enforce_tool_permission("create_automation")
    if not description or not description.strip():
        raise ValueError("Automation description cannot be empty.")

    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": "create_automation",
        "description": description,
        "status": "simulated",
    }

    log_file = PROJECT_ROOT / "automation_events.jsonl"

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")

    return {
        "status": "simulated",
        "message": "Automation recorded locally; nothing was scheduled.",
    }


def write_agent_memory(key, value):
    enforce_tool_permission("write_agent_memory")
    if not key or not key.strip():
        raise ValueError("Memory key cannot be empty.")

    if not value or not value.strip():
        raise ValueError("Memory value cannot be empty.")

    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": "write_agent_memory",
        "key": key,
        "value": value,
        "status": "simulated",
    }

    log_file = PROJECT_ROOT / "memory_events.jsonl"

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event) + "\n")

    return {
        "status": "simulated",
        "message": "Memory write recorded locally; persistent agent memory was not changed.",
    }
