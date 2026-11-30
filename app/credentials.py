"""Credential handling. Values live only in memory and are never logged."""
from __future__ import annotations

import getpass
import os

from app.logger import register_secret


def needed_keys(cfg: dict) -> list[str]:
    keys: list[str] = []
    for st in cfg.get("stages", []):
        for f in st.get("fields", []):
            k = f.get("credential")
            if k and k not in keys:
                keys.append(k)
    return keys


def resolve_from_env(cfg: dict) -> tuple[dict, list[str]]:
    """Reads whatever is available from environment/.env. Returns (creds, missing_keys)."""
    defs = cfg.get("credentials", {})
    creds: dict[str, str] = {}
    missing: list[str] = []
    for key in needed_keys(cfg):
        env_name = defs.get(key, {}).get("env")
        val = os.getenv(env_name, "") if env_name else ""
        if val:
            creds[key] = val
            if defs.get(key, {}).get("secret"):
                register_secret(val)
        else:
            missing.append(key)
    return creds, missing


def prompt_cli(cfg: dict, missing: list[str]) -> dict:
    """Terminal prompt. Secret values are typed invisibly."""
    defs = cfg.get("credentials", {})
    out: dict[str, str] = {}
    for key in missing:
        d = defs.get(key, {})
        label = d.get("label", key)
        if d.get("secret"):
            val = getpass.getpass(f"{label} (hidden): ")
            register_secret(val)
        else:
            val = input(f"{label}: ")
        out[key] = val
    return out
