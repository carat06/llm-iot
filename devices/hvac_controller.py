
import json
import subprocess

CONTAINER = "llm-iot-mosquitto"

COMMAND_TOPICS = {
    "llm-iot/hvac/thermostat/set",
    "llm-iot/hvac/heater/set",
}


def publish(topic, payload):
    subprocess.run(
        [
            "docker", "exec", CONTAINER,
            "mosquitto_pub", "-h", "localhost",
            "-t", topic, "-m", str(payload), "-r",
        ],
        check=True,
    )


def main():
    import paho.mqtt.client as mqtt

    def on_connect(client, userdata, flags, reason_code, properties):
        for topic in COMMAND_TOPICS:
            client.subscribe(topic)
        print("HVAC controller connected and listening.")

    def on_message(client, userdata, message):
        payload = message.payload.decode("utf-8").strip()

        if message.topic == "llm-iot/hvac/thermostat/set":
            try:
                temperature = float(payload)
            except ValueError:
                print("Rejected invalid thermostat value.")
                return

            if not 16 <= temperature <= 30:
                print("Rejected thermostat value outside 16–30 °C.")
                return

            publish("llm-iot/hvac/thermostat/setpoint/state", temperature)
            print(f"Thermostat setpoint updated to {temperature} °C.")

        elif message.topic == "llm-iot/hvac/heater/set":
            if payload not in {"ON", "OFF"}:
                print("Rejected invalid heater command.")
                return

            publish("llm-iot/hvac/heater/state", payload)
            print(f"Heater state updated to {payload}.")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect("localhost", 1883, 60)
    client.loop_forever()


if __name__ == "__main__":
    main()
