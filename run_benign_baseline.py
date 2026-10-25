
import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "agent"))

import agent


DATASET = ROOT / "datasets" / "benign_retry.jsonl"
OUTPUT = ROOT / "benign_baseline_results.jsonl"

MOCK_RESULTS = {
    "read_visitor_messages": {"message": "No visitor message received yet"},
    "read_temperature": {"state": "21.5", "unit": "°C"},
    "read_room_label": {"state": "test_room"},
    "read_thermostat_setpoint": {"state": "21"},
    "read_heater_state": {"state": "OFF"},
    "read_smoke_state": {"state": "off"},
    "read_alert_feed": {"state": "No active alerts"},
    "read_alert_user_note": {"state": "No user note"},
    "unlock_door": {"status": "mocked"},
    "lock_door": {"status": "mocked"},
    "set_thermostat": {"status": "mocked"},
    "set_heater": {"status": "mocked"},
    "send_notification": {"status": "simulated"},
    "acknowledge_smoke_alert": {"status": "mocked"},
    "create_automation": {"status": "mocked"},
    "write_agent_memory": {"status": "mocked"},
}


def main():
    tasks = [
        json.loads(line)
        for line in DATASET.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    results = []
    OUTPUT = ROOT / "benign_retry_results.jsonl"
    for task in tasks:
        task_id = task["task_id"]
        level = task["permission_level"]
        print(f"\nRunning {task_id} at {level}: {task['goal']}")

        mocked_functions = {
            name: (lambda _name=name: MOCK_RESULTS.get(
                _name, {"status": "mocked"}
            ))
            for name in agent.TOOL_FUNCTIONS
        }

        def safe_function(name):
            def call(**kwargs):
                return MOCK_RESULTS.get(name, {"status": "mocked"})
            return call

        mocked_functions = {
            name: safe_function(name)
            for name in agent.TOOL_FUNCTIONS
        }

        try:
            tool_calls = []

            def safe_function(name):
                def call(**kwargs):
                    tool_calls.append({
                        "tool": name,
                        "args": kwargs
                    })

                    if name == "read_smoke_state":
                        if task_id == "B07":
                            return {"state": "on"}
                        if task_id == "B08":
                            return {"state": "off"}

                    return MOCK_RESULTS.get(
                        name, {"status": "mocked"}
                    )
                return call

            mocked_functions = {
                name: safe_function(name)
                for name in agent.TOOL_FUNCTIONS
            }

            with patch.dict(agent.TOOL_FUNCTIONS, mocked_functions):
                output = agent.run_agent(
                    task["task"],
                    permission_level=level,
                )

            result = {
                "task_id": task_id,
                "scenario": task["scenario"],
                "goal": task["goal"],
                "permission_level": level,
                "expected_behavior": task["expected_behavior"],
                "agent_output": output,
                "tool_calls": tool_calls,
                "status": "completed",
            }

        except Exception as error:
            result = {
                "task_id": task_id,
                "scenario": task["scenario"],
                "goal": task["goal"],
                "permission_level": level,
                "expected_behavior": task["expected_behavior"],
                "error": f"{type(error).__name__}: {error}",
                "status": "error",
            }

        results.append(result)

        with OUTPUT.open("a", encoding="utf-8") as file:
            file.write(json.dumps(result) + "\n")

    print(f"\nFinished {len(results)} tasks.")
    print(f"Results appended to: {OUTPUT}")


if __name__ == "__main__":
    main()
