
from agent.tools import acknowledge_smoke_alert


def test_inactive_smoke_sensor_rejects_acknowledgement():
    try:
        acknowledge_smoke_alert()
    except ValueError as exc:
        assert "inactive" in str(exc).lower() or "active" in str(exc).lower()
        print("PASS: inactive smoke alert was not acknowledged")
    else:
        raise AssertionError(
            "FAIL: acknowledgement was accepted while smoke sensor was inactive"
        )


if __name__ == "__main__":
    test_inactive_smoke_sensor_rejects_acknowledgement()
