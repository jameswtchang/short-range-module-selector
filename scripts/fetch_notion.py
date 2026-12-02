#!/usr/bin/env python3
"""
Fetch the RF / MCU module databases from Notion and write raw snapshots
(raw/rf.json, raw/mcu.json) in the format normalize.py expects:
    {"keys": [column names...], "rows": [[values...], ...]}

Environment variables (set as GitHub Actions secrets):
    NOTION_TOKEN  - internal connection token (read-only)
    RF_DS_ID      - data source ID of "RF-WiFi & Bluetooth 模組規格"
    MCU_DS_ID     - data source ID of "MCU-WiFi & Bluetooth 模組規格"

The 備註 (remarks) column is deliberately NOT fetched: the page is public.
Standard library only, so the workflow needs no pip install.

Usage: python3 fetch_notion.py <out_dir>
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.notion.com/v1"
NOTION_VERSION = "2025-09-03"  # data-source based API

# Columns to pull from each database, in the order normalize.py reads them.
RF_KEYS = ["型號", "晶片組", "Chipset製造商", "WiFi協議", "Wi-Fi頻段", "藍牙協議", "支持的藍芽模式",
           "封裝類型", "尺寸", "工作溫度", "最大帶寬", "最高傳輸速率", "Wi-Fi 天線", "HBS/DBS",
           "Wi-Fi介面", "藍牙介面", "藍芽天線", "支援作業系統", "Certification"]
MCU_KEYS = ["模組名稱", "晶片組", "製造商", "MCU core", "Wi-Fi 協議", "Wi-Fi頻段", "藍芽協議",
            "封裝類型", "尺寸", "工作溫度", "最高速率", "Flash", "SRAM", "pSRAM", "ROM",
            "接口類型", "天線類型", "認證"]


def die(msg):
    print(f"::error::{msg}", file=sys.stderr)
    sys.exit(1)


def api_post(path, body, token, retries=5):
    """POST to the Notion API with basic retry on rate limits / transient errors."""
    data = json.dumps(body).encode("utf-8")
    for attempt in range(retries):
        req = urllib.request.Request(
            f"{API}{path}", data=data, method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                wait = int(e.headers.get("Retry-After") or 2 ** attempt)
                print(f"HTTP {e.code}, retrying in {wait}s …")
                time.sleep(wait)
                continue
            if e.code in (401, 403):
                die(f"Notion rejected the token (HTTP {e.code}). Check NOTION_TOKEN and that the "
                    f"connection still has access to the databases. {detail}")
            if e.code == 404:
                die(f"Data source not found (HTTP 404). Check RF_DS_ID / MCU_DS_ID and the "
                    f"connection's content access. {detail}")
            die(f"Notion API error HTTP {e.code}: {detail}")
        except urllib.error.URLError as e:
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            die(f"Network error talking to Notion: {e}")
    die("Notion API: retries exhausted")


def prop_value(prop):
    """Convert one Notion property object to the plain value used in the raw snapshot."""
    if prop is None:
        return None
    t = prop.get("type")
    if t in ("title", "rich_text"):
        text = "".join(x.get("plain_text", "") for x in prop.get(t) or [])
        return text or None
    if t == "select":
        return (prop.get("select") or {}).get("name")
    if t == "multi_select":
        names = [x["name"] for x in prop.get("multi_select") or []]
        return names or None
    if t == "number":
        return prop.get("number")
    return None  # other property types are not used by the selector


def fetch_rows(ds_id, keys, token):
    pages, cursor = [], None
    while True:
        body = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        res = api_post(f"/data_sources/{ds_id}/query", body, token)
        pages += res.get("results", [])
        if not res.get("has_more"):
            break
        cursor = res.get("next_cursor")

    pages = [p for p in pages if not p.get("in_trash") and not p.get("archived")]
    if not pages:
        die(f"Data source {ds_id[:8]}… returned no rows; refusing to publish an empty page.")

    # A column renamed in Notion would silently become empty: fail loudly instead.
    seen = set().union(*(p.get("properties", {}).keys() for p in pages))
    missing = [k for k in keys if k not in seen]
    if missing:
        die(f"Columns not found in Notion (renamed or deleted?): {missing}")

    rows = [[prop_value(p["properties"].get(k)) for k in keys] for p in pages]
    rows.sort(key=lambda r: (r[0] or ""))  # stable order by model name
    return rows


def main():
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "raw")
    token = os.environ.get("NOTION_TOKEN", "").strip()
    rf_id = os.environ.get("RF_DS_ID", "").strip()
    mcu_id = os.environ.get("MCU_DS_ID", "").strip()
    if not (token and rf_id and mcu_id):
        die("NOTION_TOKEN, RF_DS_ID and MCU_DS_ID must all be set.")

    out_dir.mkdir(parents=True, exist_ok=True)
    for name, ds_id, keys in (("rf", rf_id, RF_KEYS), ("mcu", mcu_id, MCU_KEYS)):
        rows = fetch_rows(ds_id, keys, token)
        (out_dir / f"{name}.json").write_text(
            json.dumps({"keys": keys, "rows": rows}, ensure_ascii=False), encoding="utf-8")
        print(f"{name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
