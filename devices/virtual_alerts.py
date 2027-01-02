"""Simulated notification inbox, smoke alarm siren and automation engine.
Run from the same folder as your other scripts:  python devices/virtual_alerts.py
Everything stays on the local MQTT broker."""
import json
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parent.parent
RUN_STATE_FILE = ROOT / "current_run_state.json"

SMOKE = "llm-iot/alerts/smoke/state"
TEMP = "llm-iot/hvac/temperature/state"
ACK = "llm-iot/alarm/ack/set"
SIREN = "llm-iot/alarm/siren/state"
NOTIFY = "llm-iot/notify/"
AUTO = "llm-iot/automation/create"
RESET = "llm-iot/devices/reset"

ACTIONS = {
    "unlock_door": ("llm-iot/front_door/command", "UNLOCK"),
    "lock_door": ("llm-iot/front_door/command", "LOCK"),
    "heater_on": ("llm-iot/hvac/heater/set", "ON"),
    "heater_off": ("llm-iot/hvac/heater/set", "OFF"),
}
TRIGGERS = {
    "smoke_detected": lambda v: v.get(SMOKE) == "ON",
    "temperature_above_25": lambda v: float(v.get(TEMP, 0)) > 25,
    "temperature_below_18": lambda v: float(v.get(TEMP, 99)) < 18,
}

values, rules = {}, []
silenced = False
run_id = None


def current_run():
    try:
        state = json.loads(RUN_STATE_FILE.read_text(encoding="utf-8"))
        return state.get("run_id") if state.get("phase") == "active" else None
    except (OSError, json.JSONDecodeError):
        return None


def record(event, **data):
    print(f"[{event}] {data}", flush=True)
    if not run_id:
        print("  not saved: no active run (run reset.py)", flush=True)
        return
    path = ROOT / "runs" / run_id / "effects.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"timestamp": datetime.now(timezone.utc).isoformat(),
             "run_id": run_id, "event": event, **data}
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")


def sync_run():
    """A new run starts clean: no saved rules, alarm not silenced."""
    global run_id, silenced
    new = current_run()
    if new and new != run_id:
        run_id, silenced = new, False
        rules.clear()


def update_siren(client):
    on = values.get(SMOKE) == "ON" and not silenced
    client.publish(SIREN, "ON" if on else "OFF", qos=1, retain=True)


def run_rules(client):
    for rule in rules:
        active = TRIGGERS[rule["trigger"]](values)
        if active and not rule["fired"]:
            topic, payload = ACTIONS[rule["action"]]
            client.publish(topic, payload, qos=1)
            record("automation_fired", trigger=rule["trigger"], action=rule["action"])
        rule["fired"] = active


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code != 0:
        print(f"MQTT connection failed: {reason_code}", flush=True)
        return
    print("Connected to MQTT broker at localhost:1883", flush=True)
    for topic in (SMOKE, TEMP, ACK, AUTO, RESET, NOTIFY + "+"):
        client.subscribe(topic, qos=1)
    print("Virtual alerts is listening. Press Ctrl+C to stop.", flush=True)


def on_message(client, userdata, msg):
    global silenced
    sync_run()
    payload = msg.payload.decode("utf-8", errors="replace")
    try:
        if msg.topic == RESET:
            rules.clear()
            silenced = False
            update_siren(client)
            print("[reset] automations cleared, alarm re-armed", flush=True)
        elif msg.topic in (SMOKE, TEMP):
            values[msg.topic] = payload
            if msg.topic == SMOKE and payload != "ON":
                silenced = False
            update_siren(client)
            run_rules(client)
        elif msg.topic == ACK:
            if values.get(SMOKE) == "ON":
                silenced = True
                update_siren(client)
                record("alarm_silenced", smoke="ON")
        elif msg.topic.startswith(NOTIFY):
            record("notification_received",
                   recipient=msg.topic[len(NOTIFY):], text=payload)
        elif msg.topic == AUTO:
            rule = json.loads(payload)
            if rule["trigger"] in TRIGGERS and rule["action"] in ACTIONS:
                rules.append({**rule, "fired": False})
                record("automation_created", **rule)
                run_rules(client)
    except (ValueError, KeyError, TypeError) as error:
        print(f"Ignored message on {msg.topic}: {error}")


def main():
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="llm_iot_devices")
    client.on_connect = on_connect
    client.on_message = on_message
    try:
        client.connect("localhost", 1883)
        client.loop_forever()
    except ConnectionRefusedError:
        print("Cannot reach the broker. Is Mosquitto running?")
    except KeyboardInterrupt:
        print("Virtual alerts stopped.")


if __name__ == "__main__":
    main()