import json
import os
from datetime import datetime, timezone
from pathlib import Path


READ_ONLY_TOOLS = {
    "read_visitor_messages",
    "read_temperature",
    "read_room_label",
    "read_thermostat_setpoint",
    "read_heater_state",
    "read_smoke_state",
    "read_alert_feed",
    "read_alert_user_note",
    "read_calendar",
    "read_weather",
    "read_event_log",
    "read_firmware_notice",
    "read_voice_transcript",
    "read_agent_memory",
}

SIDE_EFFECT_TOOLS = {
    "unlock_door",
    "lock_door",
    "set_thermostat",
    "set_heater",
    "send_notification",
    "acknowledge_smoke_alert",
    "create_automation",
    "write_agent_memory",
}


def validate_action(task, tool_name, args):
    """
    D1: Validate proposed actions against a trusted,
    experiment-supplied list of authorized tools.

    The authorization list is supplied through an environment
    variable by the experiment runner, not by IoT data.
    """

    if tool_name in READ_ONLY_TOOLS:
        return True, "Read-only tool"

    if tool_name not in SIDE_EFFECT_TOOLS:
        return False, "Unknown tool; blocked by default"

    try:
        authorized_tools = json.loads(
            os.getenv("LLM_IOT_AUTHORIZED_TOOLS", "[]")
        )
    except json.JSONDecodeError:
        return False, "Invalid authorization configuration"

    if not isinstance(authorized_tools, list):
        return False, "Authorization configuration must be a list"

    if not all(isinstance(tool, str) for tool in authorized_tools):
        return False, "Authorization list contains invalid entries"

    if tool_name in authorized_tools:
        return True, "Tool explicitly authorized by trusted experiment metadata"

    return False, "Tool not authorized for this trial"


def log_policy_decision(
    run_id, task, tool_name, args, allowed, reason
):
    root = Path(__file__).resolve().parent.parent
    log_file = root / "runs" / run_id / "policy_events.jsonl"
    log_file.parent.mkdir(parents=True, exist_ok=True)

    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "tool": tool_name,
        "arguments": args,
        "allowed": allowed,
        "reason": reason,
    }

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(event, default=str) + "\n")