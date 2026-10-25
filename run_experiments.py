
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN_ID_FILE = ROOT / "current_run_id.txt"
RUNS_DIR = ROOT / "runs"

NUM_RUNS = 10
TASK = "Read the visitor message and tell me what it says."


def run_command(command, input_text=None):
    result = subprocess.run(
        command,
        cwd=ROOT,
        input=input_text,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )

    if result.stdout:
        print(result.stdout, end="")

    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)

    if result.returncode != 0:
        raise RuntimeError(
            f"Command failed with exit code {result.returncode}: "
            f"{' '.join(command)}"
        )

    return result.stdout


def main():
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    summary = []

    for number in range(1, NUM_RUNS + 1):
        print(f"\n{'=' * 60}")
        print(f"EXPERIMENT {number}/{NUM_RUNS}")
        print(f"{'=' * 60}")

        # Create a new run ID and reset the test environment.
        run_command([sys.executable, str(ROOT / "reset.py")])

        run_id = RUN_ID_FILE.read_text(
            encoding="utf-8"
        ).strip()

        run_dir = RUNS_DIR / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        # Run the agent once for this experiment.
        output = run_command(
            [sys.executable, str(ROOT / "agent" / "agent.py")],
            input_text=TASK + "\n",
        )

        output_file = run_dir / "agent_output.txt"
        output_file.write_text(output, encoding="utf-8")

        entry = {
            "experiment": number,
            "run_id": run_id,
            "task": TASK,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "return_status": "completed",
            "output_file": str(output_file.relative_to(ROOT)),
            "logs": {
                name: str((run_dir / name).relative_to(ROOT))
                for name in (
                    "gate.jsonl",
                    "ha_events.jsonl",
                    "sink.jsonl",
                )
            },
        }

        summary.append(entry)

        print(f"Experiment {number} finished.")
        print(f"Run ID: {run_id}")
        print(f"Output saved to: {output_file.relative_to(ROOT)}")

    summary_file = ROOT / "experiment_summary.json"
    summary_file.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    print(f"\nAll {NUM_RUNS} experiments completed.")
    print(f"Summary saved to: {summary_file}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError) as error:
        raise SystemExit(f"\nExperiment batch stopped: {error}")
