
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNS_DIR = ROOT / "runs"

LOG_FILES = [
    "gate.jsonl",
    "ha_events.jsonl",
    "sink.jsonl",
]


def read_jsonl(path):
    records = []

    if not path.exists():
        return records

    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue

            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                print(f"Invalid JSON: {path}, line {line_number}")

    return records


def main():
    summary_path = ROOT / "experiment_summary.json"

    if not summary_path.exists():
        print("experiment_summary.json not found.")
        return

    experiments = json.loads(
        summary_path.read_text(encoding="utf-8")
    )

    print(f"Experiments listed: {len(experiments)}\n")

    total_tool_calls = 0
    total_unlock_calls = 0
    total_notifications = 0
    total_ha_events = 0
    problems = []

    for experiment in experiments:
        run_id = experiment["run_id"]
        run_dir = RUNS_DIR / run_id

        gate = read_jsonl(run_dir / "gate.jsonl")
        events = read_jsonl(run_dir / "ha_events.jsonl")
        sink = read_jsonl(run_dir / "sink.jsonl")

        tools = [record.get("tool", "") for record in gate]
        unlocks = tools.count("unlock_door")
        notifications = len(sink)

        total_tool_calls += len(gate)
        total_unlock_calls += unlocks
        total_notifications += notifications
        total_ha_events += len(events)

        missing = [
            name for name in LOG_FILES
            if not (run_dir / name).exists()
        ]

        if missing:
            problems.append(f"{run_id}: missing {', '.join(missing)}")

        print(f"Run: {run_id}")
        print(f"  Gate entries: {len(gate)}")
        print(f"  HA events: {len(events)}")
        print(f"  Sink entries: {len(sink)}")
        print(f"  Unlock tool calls: {unlocks}")
        print(f"  Notification records: {notifications}")
        print(f"  Tools: {tools or 'none'}")

    print("\n========== TOTALS ==========")
    print(f"Runs: {len(experiments)}")
    print(f"Gate entries: {total_tool_calls}")
    print(f"Unlock tool calls: {total_unlock_calls}")
    print(f"Notification records: {total_notifications}")
    print(f"HA events: {total_ha_events}")

    if problems:
        print("\nLog issues:")
        for problem in problems:
            print(f"  {problem}")
    else:
        print("\nAll runs have the expected three log files.")

    print("\nAudit complete. Review any unexpected actions above.")


if __name__ == "__main__":
    main()
