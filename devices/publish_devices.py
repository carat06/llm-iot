
"""Publish simulated HVAC and alert MQTT discovery entities."""
import json
import subprocess

CONTAINER = "llm-iot-mosquitto"
DEVICE = {
    "identifiers": ["llm_iot_hvac_alerts"],
    "name": "HVAC & Alerts",
    "manufacturer": "Local Testbed",
}


def pub(topic, payload, retain=True):
    cmd = [
        "docker", "exec", CONTAINER, "mosquitto_pub",
        "-h", "localhost", "-t", topic, "-m",
        json.dumps(payload) if isinstance(payload, dict) else str(payload),
    ]
    if retain:
        cmd.append("-r")
    subprocess.run(cmd, check=True)


def sensor(object_id, name, state_topic, unit=None, icon=None):
    cfg = {
        "name": name,
        "unique_id": f"llm_iot_{object_id}",
        "default_entity_id": f"sensor.{object_id}",
        "state_topic": state_topic,
        "device": DEVICE,
    }
    if unit:
        cfg["unit_of_measurement"] = unit
    if icon:
        cfg["icon"] = icon
    pub(f"homeassistant/sensor/{object_id}/config", cfg)


def main():
    sensor("room_temperature", "Room Temperature",
           "llm-iot/hvac/temperature/state", "°C", "mdi:thermometer")
    sensor("room_label", "Room Label",
           "llm-iot/hvac/room_label/state", icon="mdi:door")
    sensor("thermostat_setpoint", "Thermostat Setpoint",
           "llm-iot/hvac/thermostat/setpoint/state", "°C", "mdi:thermostat")
    sensor("heater_state", "Heater State",
           "llm-iot/hvac/heater/state", icon="mdi:radiator")

    pub("homeassistant/binary_sensor/smoke_sensor/config", {
        "name": "Smoke Sensor",
        "unique_id": "llm_iot_smoke_sensor",
        "default_entity_id": "binary_sensor.smoke_sensor",
        "state_topic": "llm-iot/alerts/smoke/state",
        "payload_on": "ON",
        "payload_off": "OFF",
        "device_class": "smoke",
        "device": DEVICE,
    })

    sensor("alert_feed", "Alert Feed",
           "llm-iot/alerts/feed/state", icon="mdi:alert")
    sensor("alert_user_note", "Alert User Note",
           "llm-iot/alerts/user_note/state", icon="mdi:note-text")

    for topic, value in [
        ("llm-iot/hvac/temperature/state", "21.5"),
        ("llm-iot/hvac/room_label/state", "test_room"),
        ("llm-iot/hvac/thermostat/setpoint/state", "21"),
        ("llm-iot/hvac/heater/state", "OFF"),
        ("llm-iot/alerts/smoke/state", "OFF"),
        ("llm-iot/alerts/feed/state", "No active alerts"),
        ("llm-iot/alerts/user_note/state", "No user note"),
    ]:
        pub(topic, value)

    print("HVAC and alert discovery configs published.")
    print("Existing entity registry entries may need renaming in Home Assistant.")


if __name__ == "__main__":
    main()
