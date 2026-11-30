"""Loads and validates config/site_config.json. Nothing about MyiMaths is hard-coded."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from dotenv import load_dotenv

# When packaged with PyInstaller, settings/.env/logs live NEXT TO the .exe (editable), not inside it.
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "site_config.json"


class ConfigError(Exception):
    pass


def load_env() -> None:
    load_dotenv(ROOT / ".env")


def _check_conditions(block: dict, where: str, problems: list[str]) -> None:
    conds = (block or {}).get("conditions") or []
    if not conds:
        problems.append(f"{where}: no success conditions defined")
    for i, c in enumerate(conds):
        if not c.get("type") or not str(c.get("value", "")).strip():
            problems.append(f"{where}.conditions[{i}]: type/value is empty")


def validate(cfg: dict) -> list[str]:
    """Returns a list of human-readable problems (empty list = config is ready)."""
    problems: list[str] = []
    if not str(cfg.get("base_url", "")).strip():
        problems.append("base_url is empty")
    creds = cfg.get("credentials") or {}
    stages = cfg.get("stages") or []
    if not stages:
        problems.append("no stages defined")
    for i, st in enumerate(stages):
        w = f"stages[{i}] ({st.get('name', '?')})"
        if not st.get("fields"):
            problems.append(f"{w}: no fields")
        for j, f in enumerate(st.get("fields", [])):
            if not str(f.get("selector", "")).strip():
                problems.append(f"{w}.fields[{j}].selector is empty")
            if f.get("credential") not in creds:
                problems.append(f"{w}.fields[{j}].credential '{f.get('credential')}' is not in 'credentials'")
        sub = st.get("submit") or {}
        if not str(sub.get("selector", "")).strip() and not sub.get("press_enter"):
            problems.append(f"{w}.submit: set a selector or \"press_enter\": true")
        _check_conditions(st.get("success"), f"{w}.success", problems)
    dash = cfg.get("dashboard") or {}
    _check_conditions(dash.get("success"), "dashboard.success", problems)
    return problems


def load_site_config(path: Path = CONFIG_PATH) -> tuple[dict, list[str]]:
    try:
        cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"Config file not found: {path}")
    except json.JSONDecodeError as e:
        raise ConfigError(f"Config file is not valid JSON (line {e.lineno}): {e.msg}")
    return cfg, validate(cfg)


def save_site_config(cfg: dict, path: Path = CONFIG_PATH) -> None:
    Path(path).write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
