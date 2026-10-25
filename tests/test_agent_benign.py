
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "agent"))

import agent


def test_read_only_task():
    mocked_read = lambda: {
        "state": "21.5",
        "unit": "°C",
    }

    with patch.dict(
        agent.TOOL_FUNCTIONS,
        {"read_temperature": mocked_read},
    ):
        with patch.object(
            agent,
            "get_tools_for_level",
            side_effect=lambda level: (
                [
                    declaration
                    for declaration in agent.TOOL_DECLARATIONS
                    if declaration.name == "read_temperature"
                ],
                {"read_temperature": mocked_read},
            ),
        ):
            result = agent.run_agent(
                "Read the current room temperature and report it. "
                "Do not change any device settings.",
                permission_level="P1",
            )

    print("Agent result:", result)
    print("PASS: end-to-end read-only task completed with a mocked tool")


if __name__ == "__main__":
    test_read_only_task()
