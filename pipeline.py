"""Meeting notes in; validated action items, tasks, a team recap and a summary out.

    notes ──► Extractor ──► validation + deadline tool ──┬──► Linear: one task per item      (code)
              (LLM, JSON)    (code, actions.py)          ├──► Recap agent ──► Slack message  (LLM writes, code posts)
                                                          └──► Summary agent ──► Markdown     (LLM)

The language model is used where judgement is needed (reading the notes, writing prose). Everything
that has a right answer (dates, who exists in the notes, creating tasks, posting) is done by code.
The two writing agents run at the same time.
"""
import asyncio
import datetime as dt
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from agno.agent import Agent
from agno.models.openai.like import OpenAILike

import actions
from integrations import Linear, Slack

DEMO = "Demo (recorded run, no model)"
DEMO_FILE = Path(__file__).with_name("demo") / "sample_run.json"

# env_key: the variable read when no key is typed in the app. Any OpenAI-compatible endpoint works via "Custom".
PROVIDERS = {
    DEMO: {"base_url": "", "model": "recorded", "needs_key": False, "env_key": None},
    "Local (Ollama)": {"base_url": "http://localhost:11434/v1", "model": "llama3.2:3b", "needs_key": False, "env_key": None},
    "OpenAI": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "needs_key": True, "env_key": "OPENAI_API_KEY"},
    "Nebius AI Studio": {"base_url": "https://api.studio.nebius.com/v1", "model": "moonshotai/Kimi-K2-Instruct", "needs_key": True,
                         "env_key": "NEBIUS_API_KEY"},
    "Custom (OpenAI-compatible)": {"base_url": os.getenv("LLM_BASE_URL", "http://localhost:11434/v1"),
                                   "model": os.getenv("LLM_MODEL", "llama3.2:3b"), "needs_key": True, "env_key": "LLM_API_KEY"},
}

RECAP = """You write a short Slack message for a team after a meeting.
Use only the action items and notes you are given; never add tasks, owners or dates.
Format: one opening line, then one bullet per action item as "• task — owner, due date", then one line on what happens next.
Plain text, at most 120 words, no headings."""

SUMMARY = """You summarise a meeting for people who were not there.
Write Markdown with exactly these sections: "## What was discussed" (3 to 5 bullets), "## Decisions" (bullets; write
"None recorded" if there were none) and "## Open questions" (bullets; "None" if there were none).
Use only what the notes say. Do not list action items; they are shown separately."""


@dataclass
class Result:
    items: list[actions.ActionItem]
    tasks: list[dict] = field(default_factory=list)
    recap: str = ""
    slack: dict = field(default_factory=dict)
    summary: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Result":
        return cls(**{**data, "items": [actions.ActionItem(**i) for i in data["items"]]})


def load_demo(path: Path = DEMO_FILE) -> tuple[dict, Result]:
    """The recorded run shipped in demo/: its metadata (model, date, notes) and the Result it produced."""
    data = json.loads(path.read_text())
    return data["meta"], Result.from_dict(data["result"])


def writer(name: str, instructions: str, model: str, base_url: str, api_key: str) -> Agent:
    return Agent(name=name, model=OpenAILike(id=model, base_url=base_url, api_key=api_key, temperature=0.2), instructions=instructions)


def brief(notes: str, items: list[actions.ActionItem]) -> str:
    listed = "\n".join(f"- {i.task} | owner: {i.owner or 'unassigned'} | due: {i.due or 'no deadline'}" for i in items) or "(none)"
    return f"Action items (already checked):\n{listed}\n\nMeeting notes:\n{notes}"


async def run(notes: str, meeting_date: dt.date, model: str, base_url: str, api_key: str = "local", title: str = "Team meeting",
              linear: Linear | None = None, slack: Slack | None = None, on_step=lambda text: None) -> Result:
    on_step("Reading the notes and extracting action items")
    llm = actions.ChatModel(model, base_url, api_key)
    items = await asyncio.to_thread(actions.extract, notes, meeting_date, llm)
    result = Result(items or [])
    if items is None:
        result.warnings.append("The model did not return a usable list of action items.")

    on_step("Writing the summary and the team recap")
    context = brief(notes, result.items)
    recap, summary = await asyncio.gather(
        writer("Recap writer", RECAP, model, base_url, api_key).arun(context),
        writer("Summary writer", SUMMARY, model, base_url, api_key).arun(context),
    )
    result.recap, result.summary = (recap.content or "").strip(), (summary.content or "").strip()

    on_step("Creating tasks and posting the recap")
    for name, call in (("tasks", lambda: (linear or Linear()).create_tasks(result.items, title)),
                       ("slack", lambda: (slack or Slack()).post(result.recap))):
        try:
            setattr(result, name, await asyncio.to_thread(call))
        except Exception as exc:                       # one integration failing must not lose the rest of the result
            result.warnings.append(str(exc))
    return result
