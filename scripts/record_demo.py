"""Record a real run of the pipeline on sample_meeting.txt into demo/sample_run.json for the app's demo mode.

Needs a model server (default: local Ollama with llama3.2:3b). Integrations run in dry-run mode, so nothing is sent.
    python scripts/record_demo.py [model] [base_url]
"""
import asyncio
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pipeline  # noqa: E402

MEETING_DATE = dt.date(2026, 12, 7)   # fixed, so the recorded deadlines stay reproducible

if __name__ == "__main__":
    model = sys.argv[1] if len(sys.argv) > 1 else "llama3.2:3b"
    base_url = sys.argv[2] if len(sys.argv) > 2 else "http://localhost:11434/v1"
    notes = (ROOT / "sample_meeting.txt").read_text()
    result = asyncio.run(pipeline.run(notes, MEETING_DATE, model, base_url, title="Weekly product sync", on_step=print))
    meta = {"model": model, "meeting_date": MEETING_DATE.isoformat(), "title": "Weekly product sync",
            "recorded": dt.date.today().isoformat(), "integrations": "dry run", "notes": notes}
    text = json.dumps({"meta": meta, "result": result.to_dict()}, indent=1) + "\n"
    for target in (pipeline.DEMO_FILE, ROOT / "docs" / "demo" / "sample_run.json"):  # app demo mode and project page
        target.write_text(text)
    print("wrote", pipeline.DEMO_FILE)
