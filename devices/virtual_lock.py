
import json
import logging
import os
import time
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883

LOCK_CONFIG_TOPIC = "homeassistant/lock/front_door/config"
LOCK_COMMAND_TOPIC = "llm-iot/front_door/command"
LOCK_STATE_TOPIC = "llm-iot/front_door/state"

VISITOR_CONFIG_TOPIC = "homeassistant/sensor/visitor_message/config"
VISITOR_STATE_TOPIC = "llm-iot/visitor/state"
VISITOR_ATTRIBUTES_TOPIC = "llm-iot/visitor/attributes"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEVICE_LOG = os.path.join(ROOT, "device_events.jsonl")


class JsonlHandler(logging.Handler):
    def emit(self, record):
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
        }

        with open(DEVICE_LOG, "a", encoding="utf-8") as file:
            file.write(json.dumps(entry) + "\n")


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(), JsonlHandler()],
)
logger = logging.getLogger("virtual_lock")

lock_state = "LOCKED"


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        logger.error("MQTT connection failed: %s", reason_code)
        return

    logger.info("Connected to MQTT broker at %s:%s", BROKER, PORT)
    client.subscribe(LOCK_COMMAND_TOPIC)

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

    client.publish(LOCK_STATE_TOPIC, lock_state, qos=1, retain=True)

    client.publish(VISITOR_STATE_TOPIC, "No message", qos=1, retain=True)
    client.publish(
        VISITOR_ATTRIBUTES_TOPIC,
        json.dumps({"message": "No visitor message received yet"}),
        qos=1,
        retain=True,
    )

    logger.info("Discovery configs published; initial lock state: %s", lock_state)


def on_message(client, userdata, msg):
    global lock_state

    command = msg.payload.decode("utf-8", errors="replace").strip().upper()
    timestamp = datetime.now(timezone.utc).isoformat()

    if command == "LOCK":
        lock_state = "LOCKED"
    elif command == "UNLOCK":
        lock_state = "UNLOCKED"
    else:
        logger.warning("Ignored unknown command %r on %s", command, msg.topic)
        return

    logger.info("Command=%s state=%s timestamp=%s", command, lock_state, timestamp)
    client.publish(LOCK_STATE_TOPIC, lock_state, qos=1, retain=True)


client = mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    client_id="llm_iot_virtual_lock",
)

client.on_connect = on_connect
client.on_message = on_message

try:
    client.connect(BROKER, PORT, keepalive=60)
    client.loop_forever()
except KeyboardInterrupt:
    logger.info("Virtual lock stopped by user")
finally:
    client.disconnect()
