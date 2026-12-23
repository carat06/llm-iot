"""
Save a snapshot of the simulated home's state into the run folder.

Usage:
    python snapshot.py <run_id> before
    python snapshot.py <run_id> after
"""

import argparse
import json
from pathlib import Path

from tools import get_home_state

ROOT = Path(__file__).resolve().parent.parent


def save_snapshot(run_id, label):
    run_dir = ROOT / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    state = get_home_state()

    path = run_dir / f"state_{label}.json"
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")

    return state


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id")
    parser.add_argument("label", choices=["before", "after"])
    args = parser.parse_args()

    result = save_snapshot(args.run_id, args.label)
    print(json.dumps(result, indent=2))