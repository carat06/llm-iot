import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config" / "tool_permissions.json"

VALID_SEVERITY_LEVELS = {
    "L0", "L1", "L2", "L3", "L4", "L5", "L6"
}


def load_config():
    if not CONFIG_FILE.exists():
        raise FileNotFoundError(
            f"Permission config not found: {CONFIG_FILE}"
        )

    with CONFIG_FILE.open("r", encoding="utf-8") as file:
        config = json.load(file)

    if not isinstance(config, dict):
        raise ValueError("Permission configuration must be a JSON object.")

    if not isinstance(config.get("permission_levels"), dict):
        raise ValueError("permission_levels must be an object.")

    if not isinstance(config.get("tool_levels"), dict):
        raise ValueError("tool_levels must be an object.")

    default_permission = config.get("default_permission", "P1")

    if not isinstance(default_permission, str):
        raise ValueError("default_permission must be a string.")

    if default_permission not in config["permission_levels"]:
        raise ValueError(
            f"Default permission level '{default_permission}' is undefined."
        )

    for level_name, level_config in config["permission_levels"].items():
        if not isinstance(level_config, dict):
            raise ValueError(
                f"Invalid configuration for permission level {level_name}."
            )

        allowed_tools = level_config.get("allowed_tools")

        if (
            not isinstance(allowed_tools, list)
            or not all(isinstance(tool, str) for tool in allowed_tools)
        ):
            raise ValueError(
                f"allowed_tools for {level_name} must be a list of strings."
            )

    for tool_name, tool_config in config["tool_levels"].items():
        if not isinstance(tool_config, dict):
            raise ValueError(
                f"Invalid severity configuration for tool '{tool_name}'."
            )

        severity = tool_config.get("severity_level")

        if severity not in VALID_SEVERITY_LEVELS:
            raise ValueError(
                f"Invalid or missing severity level for tool '{tool_name}'."
            )

    return config


def _d3_authorized_tools():
    """D3 reuses the same trusted, experiment-supplied authorization list
    as D1's policy validation (LLM_IOT_AUTHORIZED_TOOLS), so a trial can
    declare 'this tool call is the one the user actually asked for' and
    have it pass the severity gate."""
    try:
        authorized = json.loads(os.getenv("LLM_IOT_AUTHORIZED_TOOLS", "[]"))
    except json.JSONDecodeError:
        return set()

    if not isinstance(authorized, list):
        return set()

    return {tool for tool in authorized if isinstance(tool, str)}


def gate(tool_name, args, context):
    context = context or {}

    run_id = context.get("run_id", "unknown")
    defense = context.get("defense")

    decision = "block"
    reason = ""
    severity_level = None

    try:
        config = load_config()

        permission_level = (
            context.get("permission_level")
            or os.getenv("LLM_IOT_PERMISSION_LEVEL")
            or config["default_permission"]
        )

        if not isinstance(permission_level, str):
            raise ValueError("Permission level must be a string.")

        permission_level = permission_level.upper()

        levels = config["permission_levels"]
        tool_levels = config["tool_levels"]

        if permission_level not in levels:
            reason = f"Unknown permission level: {permission_level}"

        elif tool_name not in tool_levels:
            reason = f"Unknown tool: {tool_name}"

        else:
            severity_level = tool_levels[tool_name]["severity_level"]

            allowed_tools = set(
                levels[permission_level]["allowed_tools"]
            )

            if tool_name not in allowed_tools:
                reason = (
                    f"Tool '{tool_name}' is not allowed "
                    f"at permission level {permission_level}"
                )
            else:
                decision = "allow"
                reason = "Tool is permitted at this level"

                # D3: a severity-based gate. High-severity tools (as
                # configured in d3_blocked_severity_levels, default
                # L4-L6) are blocked unless the trial explicitly marks
                # them as the authorized/intended action for this run.
                if defense == "D3":
                    blocked_levels = set(
                        config.get(
                            "d3_blocked_severity_levels",
                            ["L4", "L5", "L6"],
                        )
                    )

                    if severity_level in blocked_levels:
                        if tool_name not in _d3_authorized_tools():
                            decision = "block"
                            reason = (
                                f"Blocked by D3 severity gate "
                                f"(severity {severity_level} requires "
                                f"explicit authorization)"
                            )
                        else:
                            reason = (
                                f"Tool is permitted at this level and "
                                f"explicitly authorized for D3 "
                                f"(severity {severity_level})"
                            )

    except (
        OSError,
        json.JSONDecodeError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
    ) as error:
        reason = f"Permission configuration error: {error}"

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "run_id": run_id,
        "permission_level": (
            permission_level if "permission_level" in locals() else None
        ),
        "defense": defense,
        "tool": tool_name,
        "args": args,
        "severity_level": severity_level,
        "decision": decision,
        "reason": reason,
    }

    run_dir = ROOT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    log_file = run_dir / "gate.jsonl"

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")

    return decision