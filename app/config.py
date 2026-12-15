"""Stage 16: versioned agent configuration.

config/v001.json, v002.json, ...   one file per version, never edited after it is written
config/current.txt                 the version the agent uses ("v001" if the file is missing)

build_graph(config=...) binds one config to the compiled graph; nodes read it with cfg().
"""
import json
from pathlib import Path

from langgraph.config import get_config

CONFIG_DIR = Path("config")
CURRENT = CONFIG_DIR / "current.txt"
EDITABLE = {"agent_prompt", "direct_prompt", "data_answer_rules", "router_descriptions",
            "retrieval_k", "max_retries"}


def current_version() -> str:
    return CURRENT.read_text(encoding="utf-8").strip() if CURRENT.exists() else "v001"


def load(config: str | dict | None = None) -> dict:
    """A version name ("v001", "candidate"), a config dict, or None for the current version."""
    if isinstance(config, dict):
        return config
    path = CONFIG_DIR / f"{config or current_version()}.json"
    if not path.exists():
        raise FileNotFoundError(f"No config {path}. Run: python improve/make_v001.py")
    data = json.loads(path.read_text(encoding="utf-8"))
    missing = EDITABLE - set(data)
    if missing:
        raise ValueError(f"{path} is missing {sorted(missing)}")
    return data


def cfg() -> dict:
    """The config of the graph that is running (set by build_graph). Outside a run: the current one."""
    try:
        bound = get_config().get("configurable", {}).get("agent_config")
    except RuntimeError:                      # not inside a graph run
        bound = None
    return bound or load()


def complexity_prompt(c: dict) -> str:
    """The Stage 10 router prompt, built from the editable route descriptions."""
    lines = ";\n".join(f"{level} = {text}" for level, text in c["router_descriptions"].items())
    return (f"{c['router_intro']}\n{lines}\n{c['router_rule']}\n\nExamples:\n"
            + "\n".join(c["router_examples"]))


def versions() -> list[str]:
    return sorted(p.stem for p in CONFIG_DIR.glob("v[0-9][0-9][0-9].json"))


def next_version() -> str:
    existing = versions()
    return f"v{int(existing[-1][1:]) + 1:03d}" if existing else "v001"


def set_current(version: str) -> None:
    load(version)                             # refuses a version that doesn't exist or is incomplete
    CURRENT.write_text(version + "\n", encoding="utf-8")
