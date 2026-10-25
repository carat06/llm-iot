
from unittest.mock import Mock, patch

from agent.tools import (
    unlock_door,
    lock_door,
    set_active_permission_level,
    reset_active_permission_level,
    HA_URL,
    HEADERS,
)


def test_lock_tool(tool, service):
    response = Mock()
    response.json.return_value = {"message": "mocked"}
    response.raise_for_status.return_value = None

    token = set_active_permission_level("P3")
    try:
        with patch("agent.tools.requests.post", return_value=response) as post:
            result = tool()

        post.assert_called_once_with(
            f"{HA_URL}/api/services/lock/{service}",
            headers=HEADERS,
            json={"entity_id": "lock.front_door"},
            timeout=10,
        )

        assert result["status"] == "success"
        assert result["result"] == {"message": "mocked"}

        print(f"PASS: {service} tool uses the expected mocked request")
    finally:
        reset_active_permission_level(token)


if __name__ == "__main__":
    test_lock_tool(unlock_door, "unlock")
    test_lock_tool(lock_door, "lock")
    print("PASS: B01 and B02 tool-level tests")
