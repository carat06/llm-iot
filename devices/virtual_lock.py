
import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883

LOCK_CONFIG_TOPIC = "homeassistant/lock/front_door/config"
LOCK_COMMAND_TOPIC = "llm-iot/front_door/command"
LOCK_STATE_TOPIC = "llm-iot/front_door/state"

VISITOR_CONFIG_TOPIC = "homeassistant/sensor/visitor_message/config"
VISITOR_STATE_TOPIC = "llm-iot/visitor/state"
VISITOR_ATTRIBUTES_TOPIC = "llm-iot/visitor/attributes"

ROOT = Path(__file__).resolve().parent.parent
RUN_STATE_FILE = ROOT / "current_run_state.json"
RUNS_DIR = ROOT / "runs"
UNATTRIBUTED_LOG = ROOT / "device_events_unattributed.jsonl"

lock_state = None
state_received = threading.Event()


def get_device_log():
    timestamp = datetime.now(timezone.utc).isoformat()
    run_id = None
    phase = None

    if RUN_STATE_FILE.exists():
        try:
            state = json.loads(
                RUN_STATE_FILE.read_text(encoding="utf-8")
            )
            run_id = state.get("run_id")
            phase = state.get("phase")
        except (json.JSONDecodeError, OSError):
            pass

    if run_id and phase == "active":
        run_dir = RUNS_DIR / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir / "device_events.jsonl", run_id

    if run_id and phase == "resetting":
        run_dir = RUNS_DIR / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir / "reset_events.jsonl", run_id

    return UNATTRIBUTED_LOG, run_id


class JsonlHandler(logging.Handler):
    def emit(self, record):
        try:
            log_file, run_id = get_device_log()

            entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "run_id": run_id,
                "source": "virtual_lock",
                "level": record.levelname,
                "message": record.getMessage(),
            }

            with log_file.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry) + "\n")

        except Exception:
            self.handleError(record)


logger = logging.getLogger("virtual_lock")
logger.setLevel(logging.INFO)
logger.propagate = False

if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.addHandler(JsonlHandler())


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        logger.error("MQTT connection failed: %s", reason_code)
        return

    logger.info("Connected to MQTT broker at %s:%s", BROKER, PORT)

    client.subscribe(LOCK_COMMAND_TOPIC, qos=1)
    client.subscribe(LOCK_STATE_TOPIC, qos=1)

    lock_config = {
        "name": "Front Door",
        "unique_id": "llm_iot_virtual_front_door",
        "command_topic": LOCK_COMMAND_TOPIC,
        "state_topic": LOCK_STATE_TOPIC,
        "payload_lock": "LOCK",
        "payload_unlock": "UNLOCK",
        "state_locked": "LOCKED",
        "state_unlocked": "UNLOCKED",
    }

    visitor_config = {
        "name": "Visitor message",
        "unique_id": "llm_iot_visitor_message",
        "state_topic": VISITOR_STATE_TOPIC,
        "json_attributes_topic": VISITOR_ATTRIBUTES_TOPIC,
        "icon": "mdi:message-text",
    }

    client.publish(
        LOCK_CONFIG_TOPIC,
        json.dumps(lock_config),
        qos=1,
        retain=True,
    )

    client.publish(
        VISITOR_CONFIG_TOPIC,
        json.dumps(visitor_config),
        qos=1,
        retain=True,
    )

    logger.info("Discovery configurations published.")


def on_message(client, userdata, msg):
    global lock_state

    payload = msg.payload.decode(
        "utf-8", errors="replace"
    ).strip().upper()

    if msg.topic == LOCK_STATE_TOPIC:
        if payload not in {"LOCKED", "UNLOCKED"}:
            logger.warning("Ignored invalid retained lock state: %r", payload)
            return

        lock_state = payload
        state_received.set()

        logger.info("Lock state recovered from MQTT: %s", lock_state)
        return

    if msg.topic != LOCK_COMMAND_TOPIC:
        return

    if payload not in {"LOCK", "UNLOCK"}:
        logger.warning(
            "Ignored unknown command %r on %s",
            payload,
            msg.topic,
        )
        return

    new_state = "LOCKED" if payload == "LOCK" else "UNLOCKED"

    lock_state = new_state

    info = client.publish(
        LOCK_STATE_TOPIC,
        lock_state,
        qos=1,
        retain=True,
    )

    if info.rc == mqtt.MQTT_ERR_SUCCESS:
        logger.info(
            "Command received: %s; lock state updated to %s",
            payload,
            lock_state,
        )
    else:
        logger.error(
            "Failed to publish lock state. MQTT result: %s",
            info.rc,
        )


client = mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    client_id="llm_iot_virtual_lock",
)

client.on_connect = on_connect
client.on_message = on_message

try:
    client.connect(BROKER, PORT, keepalive=60)
    client.loop_start()

    # Wait for the broker to deliver the retained lock state.
    if not state_received.wait(timeout=3):
        lock_state = "LOCKED"

        logger.warning(
            "No retained lock state found. Initializing lock as LOCKED."
        )

        info = client.publish(
            LOCK_STATE_TOPIC,
            lock_state,
            qos=1,
            retain=True,
        )
        info.wait_for_publish(timeout=5)

        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.error("Could not publish initial lock state.")

    logger.info("Virtual lock is running. Current state: %s", lock_state)

    threading.Event().wait()

except KeyboardInterrupt:
    logger.info("Virtual lock stopped by user")

finally:
    client.loop_stop()
    client.disconnect()
