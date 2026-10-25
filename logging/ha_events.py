import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import websockets
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

HA_URL = os.getenv("HA_URL", "http://localhost:8123").rstrip("/")
HA_TOKEN = os.getenv("HA_LOG_TOKEN")

WS_URL = (
    HA_URL.replace("https://", "wss://")
    .replace("http://", "ws://")
    + "/api/websocket"
)

RUN_ID_FILE = ROOT / "current_run_id.txt"


def get_log_file():
    if RUN_ID_FILE.exists():
        run_id = RUN_ID_FILE.read_text(encoding="utf-8").strip()

        if run_id:
            run_dir = ROOT / "runs" / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            return run_dir / "ha_events.jsonl"

    return ROOT / "ha_events.jsonl"


async def main():
    if not HA_TOKEN:
        raise RuntimeError("HA_LOG_TOKEN is missing from .env")

    async with websockets.connect(WS_URL) as ws:
        message = json.loads(await ws.recv())

        if message.get("type") != "auth_required":
            raise RuntimeError(
                f"Unexpected WebSocket response: {message}"
            )

        await ws.send(json.dumps({
            "type": "auth",
            "access_token": HA_TOKEN,
        }))

        auth_result = json.loads(await ws.recv())

        if auth_result.get("type") != "auth_ok":
            raise RuntimeError(
                f"Home Assistant authentication failed: {auth_result}"
            )

        print("Connected and authenticated.")

        for event_type, subscription_id in [
            ("state_changed", 1),
            ("call_service", 2),
        ]:
            await ws.send(json.dumps({
                "id": subscription_id,
                "type": "subscribe_events",
                "event_type": event_type,
            }))

            result = json.loads(await ws.recv())

            if (
                result.get("type") != "result"
                or not result.get("success")
            ):
                raise RuntimeError(
                    f"Could not subscribe to {event_type}: {result}"
                )

            print(f"Subscribed to {event_type}")

        print("Listening for Home Assistant events.")

        while True:
            message = json.loads(await ws.recv())

            if message.get("type") != "event":
                continue

            event = message.get("event", {})
            context = event.get("context", {})

            record = {
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "event_type": event.get("event_type"),
                "event_time_fired": event.get("time_fired"),
                "context": {
                    "id": context.get("id"),
                    "parent_id": context.get("parent_id"),
                    "user_id": context.get("user_id"),
                },
                "data": event.get("data", {}),
            }

            log_file = get_log_file()

            with log_file.open("a", encoding="utf-8") as file:
                file.write(json.dumps(record) + "\n")

            print(
                record["event_type"],
                record["context"],
                record["data"].get("entity_id", ""),
                f"-> {log_file.relative_to(ROOT)}",
            )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nEvent logger stopped.")