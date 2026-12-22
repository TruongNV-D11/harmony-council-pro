from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.request import urlopen

GAME_ALIASES: dict[str, str] = {
    "5x35": "power535",
    "power535": "power535",
    "power_535": "power535",
    "6x45": "power645",
    "power645": "power645",
    "power_645": "power645",
    "6x55": "power655",
    "power655": "power655",
    "power_655": "power655",
}

SEED_URLS: dict[str, str] = {
    "power535": "https://raw.githubusercontent.com/vietvudanh/vietlott-data/main/data/power535.jsonl",
    "power645": "https://raw.githubusercontent.com/vietvudanh/vietlott-data/main/data/power645.jsonl",
    "power655": "https://raw.githubusercontent.com/vietvudanh/vietlott-data/main/data/power655.jsonl",
}


def _get_secret_or_env(key: str, default: str) -> str:
    val = os.getenv(key)
    if val:
        return val.strip()
    try:
        import streamlit as st  # type: ignore

        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return default


def _parse_jsonl_text(text: str, game: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "numbers" not in obj and isinstance(obj.get("result"), list):
            seq = [int(x) for x in obj["result"]]
            if game == "power655" and len(seq) == 7:
                obj["numbers"] = sorted(seq[:6])
                obj["bonus"] = seq[6]
            elif game == "power535" and len(seq) == 6:
                obj["numbers"] = sorted(seq[:5])
                obj["bonus"] = seq[5]
            else:
                obj["numbers"] = sorted(seq)
        obj.setdefault("game", game)
        rows.append(obj)
    return rows


def load_game_history(game_key: str, limit: int | None = None) -> list[dict[str, Any]]:
    game = GAME_ALIASES.get(game_key.strip().lower())
    if not game:
        raise ValueError(f"Unsupported game: {game_key}")

    local_path = Path("data") / f"{game}.jsonl"
    if local_path.exists():
        rows = _parse_jsonl_text(local_path.read_text(encoding="utf-8"), game)
        return rows[-limit:] if limit else rows

    repo = _get_secret_or_env("VIETLOTT_OWN_GITHUB_REPO", "TruongNV-D11/harmony-council-pro")
    branch = _get_secret_or_env("VIETLOTT_OWN_GITHUB_BRANCH", "main")
    own_raw_url = f"https://raw.githubusercontent.com/{repo}/{branch}/data/{game}.jsonl"

    for url in (own_raw_url, SEED_URLS[game]):
        try:
            with urlopen(url, timeout=20) as resp:
                text = resp.read().decode("utf-8")
            rows = _parse_jsonl_text(text, game)
            if rows:
                return rows[-limit:] if limit else rows
        except Exception:
            continue

    return []
