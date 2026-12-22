from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
DATA_DIR = Path("data")
HEALTH_FILE = DATA_DIR / "source_health.json"

PRODUCTS: dict[str, dict[str, Any]] = {
    "power535": {
        "file": DATA_DIR / "power535.jsonl",
        "main_count": 5,
        "min_num": 1,
        "max_num": 35,
        "has_bonus": True,
        "slots": ("13:00", "21:00"),
        "seed_url": "https://raw.githubusercontent.com/vietvudanh/vietlott-data/main/data/power535.jsonl",
        "sources": [
            "https://www.vietlott.vn/vi/trung-thuong/ket-qua-trung-thuong/winning-number-power-535",
        ],
    },
    "power645": {
        "file": DATA_DIR / "power645.jsonl",
        "main_count": 6,
        "min_num": 1,
        "max_num": 45,
        "has_bonus": False,
        "slots": ("21:00",),
        "seed_url": "https://raw.githubusercontent.com/vietvudanh/vietlott-data/main/data/power645.jsonl",
        "sources": [
            "https://www.vietlott.vn/vi/trung-thuong/ket-qua-trung-thuong/winning-number-mega-645",
        ],
    },
    "power655": {
        "file": DATA_DIR / "power655.jsonl",
        "main_count": 6,
        "min_num": 1,
        "max_num": 55,
        "has_bonus": True,
        "slots": ("21:00",),
        "seed_url": "https://raw.githubusercontent.com/vietvudanh/vietlott-data/main/data/power655.jsonl",
        "sources": [
            "https://www.vietlott.vn/vi/trung-thuong/ket-qua-trung-thuong/winning-number-655",
        ],
    },
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8",
}


def load_json_safe(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return dict(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return dict(default)


def save_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def normalize_row(game: str, raw: dict[str, Any], default_source: str = "unknown") -> dict[str, Any] | None:
    cfg = PRODUCTS[game]
    date_str = str(raw.get("date") or "").strip()[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        return None

    slot = str(raw.get("slot") or "").strip()
    if slot not in cfg["slots"]:
        process_time = str(raw.get("process_time") or "")
        if game == "power535":
            if "T12:" in process_time:
                slot = "13:00"
            elif "T00:" in process_time:
                slot = "21:00"
            else:
                slot = "13:00" if str(raw.get("id", "")).endswith(("1", "3", "5", "7", "9")) else "21:00"
        else:
            slot = cfg["slots"][-1]

    seq = raw.get("numbers")
    if seq is None and isinstance(raw.get("result"), list):
        seq = raw["result"]
    if not isinstance(seq, list):
        return None

    try:
        nums = [int(x) for x in seq]
    except (TypeError, ValueError):
        return None

    main_cnt = cfg["main_count"]
    bonus: int | None = None
    if cfg["has_bonus"]:
        if len(nums) == main_cnt + 1:
            mains, bonus = nums[:main_cnt], nums[main_cnt]
        elif len(nums) == main_cnt and raw.get("bonus") is not None:
            mains, bonus = nums, int(raw["bonus"])
        else:
            return None
        if not (cfg["min_num"] <= bonus <= cfg["max_num"]):
            return None
    else:
        if len(nums) != main_cnt:
            return None
        mains = nums

    if any(not (cfg["min_num"] <= n <= cfg["max_num"]) for n in mains):
        return None
    if len(set(mains)) != len(mains):
        return None

    draw_id = str(raw.get("draw_id") or raw.get("id") or "").strip()
    now_iso = dt.datetime.now(VN_TZ).isoformat(timespec="seconds")

    row: dict[str, Any] = {
        "game": game,
        "date": date_str,
        "slot": slot,
        "draw_id": draw_id,
        "numbers": sorted(mains),
        "source": str(raw.get("source") or default_source),
        "updated_at": str(raw.get("updated_at") or now_iso),
    }
    if cfg["has_bonus"]:
        row["bonus"] = bonus
    return row


def load_jsonl(path: Path, game: str) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        norm = normalize_row(game, obj, default_source=obj.get("source", "local"))
        if norm:
            rows.append(norm)
    return rows


def dedupe_and_sort(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row["date"], row["slot"])
        prev = by_key.get(key)
        if prev is None or (row.get("draw_id") or "") >= (prev.get("draw_id") or ""):
            by_key[key] = row
    return sorted(by_key.values(), key=lambda r: (r["date"], r["slot"], r["draw_id"]))


def save_jsonl_atomic(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        bak = path.with_suffix(path.suffix + ".bak")
        bak.write_bytes(path.read_bytes())
    tmp = path.with_suffix(path.suffix + ".tmp")
    content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def fetch_seed_rows(session: requests.Session, game: str) -> list[dict[str, Any]]:
    url = PRODUCTS[game]["seed_url"]
    resp = session.get(url, timeout=25)
    resp.raise_for_status()
    rows: list[dict[str, Any]] = []
    for line in resp.text.splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        norm = normalize_row(game, obj, default_source="vietvudanh-seed")
        if norm:
            rows.append(norm)
    return rows


def parse_html_candidates(game: str, html: str, source_url: str) -> list[dict[str, Any]]:
    cfg = PRODUCTS[game]
    rows: list[dict[str, Any]] = []
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    date_matches = list(re.finditer(r"\b(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})\b", text))
    need = cfg["main_count"] + (1 if cfg["has_bonus"] else 0)
    for m in date_matches:
        raw_date = m.group(1)
        if "/" in raw_date:
            d, mo, y = raw_date.split("/")
            iso_date = f"{y}-{mo}-{d}"
        else:
            iso_date = raw_date
        window = text[m.end() : m.end() + 180]
        nums = [int(x) for x in re.findall(r"\b\d{1,2}\b", window)]
        valid = [n for n in nums if cfg["min_num"] <= n <= cfg["max_num"]]
        if len(valid) >= need:
            candidate = valid[:need]
            norm = normalize_row(
                game,
                {"date": iso_date, "slot": cfg["slots"][-1], "numbers": candidate, "source": source_url},
                default_source=source_url,
            )
            if norm:
                rows.append(norm)
    return rows


def source_in_cooldown(health: dict[str, Any], url: str, now_ts: float) -> bool:
    entry = health.get(url) or {}
    return float(entry.get("cooldown_until", 0.0)) > now_ts


def record_source_result(health: dict[str, Any], url: str, ok: bool, status: str, now_ts: float) -> None:
    entry = dict(health.get(url) or {"fails": 0, "last_status": "", "cooldown_until": 0.0})
    if ok:
        entry["fails"] = 0
        entry["cooldown_until"] = 0.0
    else:
        entry["fails"] = int(entry.get("fails", 0)) + 1
        backoff = min(3600 * (2 ** min(entry["fails"] - 1, 4)), 86400)
        entry["cooldown_until"] = now_ts + backoff
    entry["last_status"] = status
    entry["updated_at"] = dt.datetime.fromtimestamp(now_ts, tz=VN_TZ).isoformat(timespec="seconds")
    health[url] = entry


def run_game(
    session: requests.Session,
    game: str,
    health: dict[str, Any],
    seed_if_empty: bool = True,
) -> dict[str, int]:
    cfg = PRODUCTS[game]
    existing = load_jsonl(cfg["file"], game)
    merged = list(existing)
    now_ts = time.time()

    seeded = 0
    if seed_if_empty and not existing:
        try:
            seed_rows = fetch_seed_rows(session, game)
            merged.extend(seed_rows)
            seeded = len(seed_rows)
        except Exception as exc:
            record_source_result(health, cfg["seed_url"], False, f"seed_err:{type(exc).__name__}", now_ts)

    fetched = 0
    for url in cfg["sources"]:
        if source_in_cooldown(health, url, now_ts):
            continue
        try:
            resp = session.get(url, timeout=20)
            if resp.status_code in (403, 429) or resp.status_code >= 500:
                record_source_result(health, url, False, f"http_{resp.status_code}", now_ts)
                continue
            resp.raise_for_status()
            parsed = parse_html_candidates(game, resp.text, url)
            if not parsed:
                record_source_result(health, url, False, "empty_parse", now_ts)
                continue
            merged.extend(parsed)
            fetched += len(parsed)
            record_source_result(health, url, True, f"http_{resp.status_code}", now_ts)
            break
        except Exception as exc:
            record_source_result(health, url, False, f"err:{type(exc).__name__}", now_ts)

    final_rows = dedupe_and_sort(merged)
    save_jsonl_atomic(cfg["file"], final_rows)
    return {
        "before": len(existing),
        "seeded": seeded,
        "fetched": fetched,
        "after": len(final_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Vietlott crawler for 5x35, 6x45, 6x55")
    parser.add_argument("--games", nargs="+", default=["power535", "power645", "power655"])
    parser.add_argument("--no-seed", action="store_true")
    args = parser.parse_args()

    health = load_json_safe(HEALTH_FILE, {})
    session = requests.Session()
    session.headers.update(HEADERS)

    summary: dict[str, Any] = {}
    for game in args.games:
        if game not in PRODUCTS:
            raise ValueError(f"Unsupported game: {game}")
        summary[game] = run_game(session, game, health, seed_if_empty=not args.no_seed)

    save_json_atomic(HEALTH_FILE, health)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
