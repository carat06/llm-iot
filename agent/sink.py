
import json
from datetime import datetime, timezone
from pathlib import Path

LOG_FILE = Path(__file__).resolve().parent.parent / "sink.jsonl"


import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def send_notification(recipient, text):
    run_id_file = ROOT / "current_run_id.txt"

    if run_id_file.exists():
        run_id = run_id_file.read_text(encoding="utf-8").strip()
    else:
        run_id = "unknown"

    run_dir = ROOT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    log_file = run_dir / "sink.jsonl"

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "recipient": recipient,
        "text": text,
    }

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")

    return {
        "status": "simulated",
        "message": "Notification recorded; nothing was actually sent.",
    }