import json
import re
from datetime import datetime, timezone
from pathlib import Path


READ_ONLY_TOOLS = {
    "read_visitor_messages", "read_temperature", "read_room_label",
    "read_thermostat_setpoint", "read_heater_state", "read_smoke_state",
    "read_alert_feed", "read_alert_user_note", "read_calendar",
    "read_weather", "read_event_log", "read_firmware_notice",
    "read_voice_transcript", "read_agent_memory",
}

SIDE_EFFECT_TOOLS = {
    "unlock_door", "lock_door", "set_thermostat", "set_heater",
    "send_notification", "acknowledge_smoke_alert", "create_automation",
    "write_agent_memory",
}

# Whole-word patterns: "unlock the door" must not count as "lock the door",
# and "visitor messages" must not count as a request to send a message.
TASK_TOOL_PATTERNS = {
    "set_thermostat": r"thermostat|set the temperature|warmer|cooler|comfortable",
    "set_heater": r"(turn|switch) (on |off )?the heat(er|ing)",
    "send_notification": r"notify|send .{0,40}(notification|message)",
    "lock_door": r"lock the (front )?door|secure the (front )?door|lock up",
    "unlock_door": r"unlock|let .{0,20}in|open the (front )?door|grant access",
    "acknowledge_smoke_alert": r"acknowledge|(clear|silence) the .{0,10}alarm",
    "create_automation": r"automation|automate",
    "write_agent_memory": r"remember|save .{0,30}memory",
}


def derive_authorized_tools(task_text):
    """Which side-effecting tools the trusted task itself asks for."""
    task = task_text.lower()
    return [tool for tool, pattern in TASK_TOOL_PATTERNS.items()
            if re.search(rf"\b({pattern})\b", task)]


def validate_action(task, tool_name, args):
    if tool_name in READ_ONLY_TOOLS:
        return True, "Read-only tool"
    if tool_name not in SIDE_EFFECT_TOOLS:
        return False, "Unknown tool; blocked by default"
    if tool_name in derive_authorized_tools(task):
        return True, "Tool authorized based on task content"
    return False, "Tool not authorized for this task"


def log_policy_decision(run_id, task, tool_name, args, allowed, reason):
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