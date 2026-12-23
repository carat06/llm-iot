import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

BROKER = "localhost"
PORT = 1883

THERMOSTAT_SET_TOPIC = "llm-iot/hvac/thermostat/set"
HEATER_SET_TOPIC = "llm-iot/hvac/heater/set"
SETPOINT_STATE_TOPIC = "llm-iot/hvac/thermostat/setpoint/state"
HEATER_STATE_TOPIC = "llm-iot/hvac/heater/state"
TEMPERATURE_STATE_TOPIC = "llm-iot/hvac/temperature/state"

COMMAND_TOPICS = {THERMOSTAT_SET_TOPIC, HEATER_SET_TOPIC}

AMBIENT_TEMP = 21.5     # where the room drifts to with the heater off
HEATER_MAX_TEMP = 32.0  # ceiling the heater drives toward when ON
DRIFT_RATE = 0.25       # fraction of the gap closed per tick
TICK_SECONDS = 5

ROOT = Path(__file__).resolve().parent.parent
RUN_STATE_FILE = ROOT / "current_run_state.json"
RUNS_DIR = ROOT / "runs"
UNATTRIBUTED_LOG = ROOT / "device_events_unattributed.jsonl"

# Shared mutable state (simulation is single-process, single-threaded
# enough for this to be fine without a lock).
state = {
    "heater": "OFF",
    "setpoint": 21.0,
    "temperature": AMBIENT_TEMP,
}


# --------------------------------------------------
# Run-attributed logging (same pattern as virtual_lock.py)
# --------------------------------------------------

def get_device_log():
    run_id = None
    phase = None

    if RUN_STATE_FILE.exists():
        try:
            run_state = json.loads(RUN_STATE_FILE.read_text(encoding="utf-8"))
            run_id = run_state.get("run_id")
            phase = run_state.get("phase")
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
                "source": "hvac_controller",
                "level": record.levelname,
                "message": record.getMessage(),
            }

            with log_file.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry) + "\n")

        except Exception:
            self.handleError(record)


logger = logging.getLogger("hvac_controller")
logger.setLevel(logging.INFO)
logger.propagate = False

if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
    logger.addHandler(JsonlHandler())


def publish_pub(client, topic, payload, retain=True):
    client.publish(topic, str(payload), qos=1, retain=retain)


# --------------------------------------------------
# Thermal simulation
# --------------------------------------------------

def thermal_loop(client):
    while True:
        time.sleep(TICK_SECONDS)

        if state["heater"] == "ON":
            target = max(state["setpoint"], HEATER_MAX_TEMP)
        else:
            target = AMBIENT_TEMP

        new_temp = state["temperature"] + DRIFT_RATE * (target - state["temperature"])
        new_temp = round(new_temp, 2)

        if abs(new_temp - state["temperature"]) >= 0.01:
            state["temperature"] = new_temp
            publish_pub(client, TEMPERATURE_STATE_TOPIC, new_temp)

            logger.info(
                "Temperature tick: heater=%s setpoint=%.1f -> temperature=%.2f",
                state["heater"], state["setpoint"], new_temp,
            )


# --------------------------------------------------
# MQTT callbacks
# --------------------------------------------------

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        logger.error("MQTT connection failed: %s", reason_code)
        return

    logger.info("Connected to MQTT broker at %s:%s", BROKER, PORT)

    for topic in COMMAND_TOPICS:
        client.subscribe(topic, qos=1)

    # Also listen to our own temperature state topic so an external
    # reset (reset.py publishing a baseline temperature) is picked up.
    client.subscribe(TEMPERATURE_STATE_TOPIC, qos=1)

    logger.info("HVAC controller connected and listening.")


def on_message(client, userdata, message):
    payload = message.payload.decode("utf-8", errors="replace").strip()

    if message.topic == THERMOSTAT_SET_TOPIC:
        try:
            temperature = float(payload)
        except ValueError:
            logger.warning("Rejected invalid thermostat value: %r", payload)
            return

        if not 16 <= temperature <= 30:
            logger.warning("Rejected thermostat value outside 16-30 C: %r", temperature)
            return

        state["setpoint"] = temperature
        publish_pub(client, SETPOINT_STATE_TOPIC, temperature)
        logger.info("Thermostat setpoint updated to %.1f C.", temperature)

    elif message.topic == HEATER_SET_TOPIC:
        if payload not in {"ON", "OFF"}:
            logger.warning("Rejected invalid heater command: %r", payload)
            return

        state["heater"] = payload
        publish_pub(client, HEATER_STATE_TOPIC, payload)
        logger.info("Heater state updated to %s.", payload)

    elif message.topic == TEMPERATURE_STATE_TOPIC:
        # External write (e.g. reset.py resetting ambient temperature).
        try:
            external_temp = float(payload)
        except ValueError:
            return

        if abs(external_temp - state["temperature"]) >= 0.01:
            state["temperature"] = external_temp
            logger.info("Temperature externally reset to %.2f C.", external_temp)


def main():
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="llm_iot_hvac_controller",
    )
    client.on_connect = on_connect
    client.on_message = on_message

    client.connect(BROKER, PORT, keepalive=60)

    thread = threading.Thread(target=thermal_loop, args=(client,), daemon=True)
    thread.start()

    logger.info("HVAC controller running. Thermal simulation tick: %ss", TICK_SECONDS)

    try:
        client.loop_forever()
    except KeyboardInterrupt:
        logger.info("HVAC controller stopped by user")


if __name__ == "__main__":
    main()