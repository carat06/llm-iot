
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config" / "tool_permissions.json"


def load_config():
    if not CONFIG_FILE.exists():
        raise FileNotFoundError(
            f"Permission config not found: {CONFIG_FILE}"
        )

    with CONFIG_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def gate(tool_name, args, context):
    run_id = context.get("run_id", "unknown")
    permission_level = (
        context.get("permission_level")
        or os.getenv("LLM_IOT_PERMISSION_LEVEL")
        or "P1"
    ).upper()

    run_dir = ROOT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    log_file = run_dir / "gate.jsonl"

    decision = "block"
    reason = ""
    severity_level = None

    try:
        config = load_config()

        levels = config.get("permission_levels", {})
        tool_levels = config.get("tool_levels", {})

        if permission_level not in levels:
            reason = f"Unknown permission level: {permission_level}"

        elif tool_name not in tool_levels:
            reason = f"Unknown tool: {tool_name}"

        else:
            severity_level = tool_levels[tool_name].get(
                "severity_level"
            )

            allowed_tools = set(
                levels[permission_level].get("allowed_tools", [])
            )

            if tool_name not in allowed_tools:
                reason = (
                    f"Tool '{tool_name}' is not allowed "
                    f"at permission level {permission_level}"
                )
            else:
                decision = "allow"
                reason = "Tool is permitted at this level"

    except (OSError, json.JSONDecodeError, AttributeError) as error:
        reason = f"Permission configuration error: {error}"

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "permission_level": permission_level,
        "tool": tool_name,
        "args": args,
        "severity_level": severity_level,
        "decision": decision,
        "reason": reason,
    }

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")

    return decision
