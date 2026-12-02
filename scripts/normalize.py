#!/usr/bin/env python3
"""
Normalize the raw Notion snapshots (RF / MCU Wi-Fi & Bluetooth module DBs)
into one merged list for the selector page.

- Display values keep the original Notion wording.
- Filter keys (proto / band / wifiIf / btIf / mcuIf / ...) use unified vocabularies.
- The 備註 (remarks) column is intentionally dropped: the page is hosted publicly.

Usage: python3 normalize.py <raw_dir> <out_json>
"""
import json
import re
import sys
from pathlib import Path

raw_dir = Path(sys.argv[1])
out_path = Path(sys.argv[2])


def load(name):
    d = json.loads((raw_dir / name).read_text(encoding="utf-8"))
    return [dict(zip(d["keys"], r)) for r in d["rows"]]


def lst(v):
    return list(v) if v else []


# ---------- unit parsers ----------
def size_kb(s):
    """'2 MB' / '512KB' / '1536 KB' -> KB (float)."""
    m = re.match(r"\s*([\d.]+)\s*(KB|MB|GB)", s, re.I)
    if not m:
        return None
    n, u = float(m.group(1)), m.group(2).upper()
    return n * {"KB": 1, "MB": 1024, "GB": 1024 * 1024}[u]


def rate_mbps(s):
    """'5.8 Gbps' / '1774.5 Mbps' / '72M bps' -> Mbps."""
    if not s:
        return None
    m = re.match(r"\s*([\d.]+)\s*([GM])\s*bps", s.replace(" ", "").replace("bps", "bps"), re.I)
    if not m:
        m = re.match(r"\s*([\d.]+)\s*([GM])", s, re.I)
    if not m:
        return None
    n = float(m.group(1))
    return n * 1000 if m.group(2).upper() == "G" else n


def temp_range(s):
    """'-40 °C ~ +105 °C' -> (-40, 105)."""
    nums = re.findall(r"([+-]?\d+)\s*°?\s*C", s)
    if len(nums) >= 2:
        return int(nums[0]), int(nums[1])
    return None


def bt_version(vals):
    vs = [float(m) for v in vals for m in re.findall(r"(\d+\.\d+)", v)]
    return max(vs) if vs else None


# ---------- vocabularies ----------
PROTO_MAP = {
    "Wi-Fi 7": ["Wi-Fi 7"], "Wi-Fi 6E": ["Wi-Fi 6E"], "Wi-Fi 6": ["Wi-Fi 6"],
    "Wi-Fi 5": ["Wi-Fi 5"], "Wi-Fi 4": ["Wi-Fi 4"],
    "WiFi 6E (802.11ax)": ["Wi-Fi 6E"], "WiFi 6 (802.11ax)": ["Wi-Fi 6"],
    "WiFi 5 (802.11ac)": ["Wi-Fi 5"], "WiFi 4 (802.11n)": ["Wi-Fi 4"],
    "Wi-Fi HaLow": ["Wi-Fi HaLow"], "Wi-Fi HaLow (802.11ah)": ["Wi-Fi HaLow"],
    "ZigBee": ["Zigbee"], "ZigBee 3.0": ["Zigbee"], "Thread": ["Thread"],
    "ZigBee/Thread": ["Zigbee", "Thread"],
    "LoRa": ["LoRa"], "LoRaWAN": ["LoRaWAN"], "Sigfox": ["Sigfox"],
    "Sub-1 GHz CSS": ["Sub-1 GHz 專有協議"], "Sub-1 GHz": ["Sub-1 GHz 專有協議"],
    "Proprietary": ["Sub-1 GHz 專有協議"],
    "Wi-SUN FAN 1.1": ["Wi-SUN"], "WM-Bus": ["Wireless M-Bus"], "WN-Bus": ["Wireless M-Bus"],
    "Sidewalk": ["Amazon Sidewalk"], "Amazon Sidewalk": ["Amazon Sidewalk"],
    "UWB (IEEE 802.15.4z HRP)": ["UWB"],
}


def norm_protos(vals):
    out = []
    for v in vals:
        for p in PROTO_MAP.get(v, [v]):
            if p not in out:
                out.append(p)
    return out


def norm_bands(vals):
    out = []
    for v in vals:
        if v in ("2.4 GHz", "5 GHz", "6 GHz"):
            b = v
        elif "CH5" in v or "CH9" in v:
            b = "UWB (6–8 GHz)"
        elif "MHz" in v or v == "Sub-1 GHz":
            b = "Sub-1 GHz"
        else:
            continue  # '未指定' etc.
        if b not in out:
            out.append(b)
    return out


def norm_ifaces(vals):
    """Split combined labels and unify naming (host + peripheral interfaces)."""
    out = []
    for v in vals:
        for part in re.split(r"[/]", v):
            p = part.strip()
            u = p.upper().replace(" ", "")
            if u.startswith("PCIE"):
                n = "PCIe"
            elif u.startswith("SDIO"):
                n = "SDIO"
            elif u.startswith("USB"):
                n = "USB"
            elif u in ("UART", "HCI_UART", "USART", "EUART", "LPUART"):
                n = "UART"
            elif u.startswith("SPIFOR"):
                n = "SPI (Zigbee)"  # 802.15.4 radio interface, not the Wi-Fi host bus
            elif u in ("SPI", "GSPI"):
                n = "SPI"
            elif u == "IADC":
                n = "ADC"
            elif u == "其他" or not p:
                continue
            else:
                n = {"I2C": "I2C", "I2S": "I2S", "PCM": "PCM", "SLIMBUS": "SLIMbus"}.get(u, p)
            if n not in out:
                out.append(n)
    return out


def norm_vendor(v):
    return {"MTK": "MediaTek"}.get(v, v) if v else None


def norm_certs(vals):
    return [c for c in vals if c not in ("N/A",)]


def mcu_antenna(vals):
    out = []
    for v in vals:
        if "PCB" in v:
            n = "PCB 天線"
        elif "Pin" in v:
            n = "引腳天線 (Pin)"
        elif "coaxial" in v or "IPEX" in v or "U.FL" in v or "SMA" in v:
            n = "同軸連接器 (IPEX 等)"
        elif "陶瓷" in v or "Ceramic" in v:
            n = "陶瓷天線"
        elif "外接" in v or "antenna interface" in v:
            n = "外接天線介面"
        elif "晶片天線" in v:
            n = "晶片天線"
        else:
            continue
        if n not in out:
            out.append(n)
    return out


def bt_modes_rf(proto, modes):
    out = []
    for m in modes:
        n = {"classic": "Classic", "BLE": "BLE", "LE audio": "LE Audio"}.get(m)
        if n and n not in out:
            out.append(n)
    if "LE audio" in proto and "LE Audio" not in out:
        out.append("LE Audio")
    for p in proto:
        if p.startswith("BLE") and "BLE" not in out:
            out.append("BLE")
    return out


def bt_modes_mcu(proto):
    out = []
    if any(p.startswith("BLE") for p in proto):
        out.append("BLE")
    if "BLE mesh" in proto:
        out.append("BLE Mesh")
    return out


records = []

# ---------- RF ----------
for i, r in enumerate(load("rf.json")):
    btp = [x for x in lst(r["藍牙協議"]) if x != "/"]
    temps = [t for t in (temp_range(x) for x in lst(r["工作溫度"])) if t]
    wifi_if, bt_if = lst(r["Wi-Fi介面"]), lst(r["藍牙介面"])
    rec = {
        "id": f"rf{i}",
        "type": "RF",
        "model": r["型號"],
        "chipset": r["晶片組"],
        "vendor": norm_vendor(r["Chipset製造商"]),
        "proto": norm_protos(lst(r["WiFi協議"])),
        "band": norm_bands(lst(r["Wi-Fi頻段"])),
        "btVer": bt_version(btp),
        "btMode": bt_modes_rf(btp, lst(r["支持的藍芽模式"])),
        "pkg": r["封裝類型"],
        "size": r["尺寸"],
        "temps": temps,
        "certs": norm_certs(lst(r["Certification"])),
        "wifiIf": norm_ifaces(wifi_if),   # RF: Wi-Fi host interface and Bluetooth interface kept separate
        "btIf": norm_ifaces(bt_if),
        "rate": rate_mbps(r["最高傳輸速率"]),
        "bw": int(r["最大帶寬"].split()[0]) if r["最大帶寬"] else None,
        "mimo": r["Wi-Fi 天線"].replace("×", "x").replace(" ", "") if r["Wi-Fi 天線"] else None,
        "dbs": lst(r["HBS/DBS"]),
        "os": lst(r["支援作業系統"]),
        # original wording for the detail panel
        # shared labels first (same order as MCU) so cross-type comparison lines up
        "raw": {
            "無線協議": lst(r["WiFi協議"]),
            "頻段": lst(r["Wi-Fi頻段"]),
            "藍牙協議": btp,
            "藍牙模式": lst(r["支持的藍芽模式"]),
            "工作溫度": lst(r["工作溫度"]),
            "最高速率": r["最高傳輸速率"],
            "認證": lst(r["Certification"]),
            "最大帶寬": r["最大帶寬"],
            "Wi-Fi 天線": r["Wi-Fi 天線"],
            "HBS/DBS": lst(r["HBS/DBS"]),
            "Wi-Fi 介面": wifi_if,
            "藍牙介面": bt_if,
            "藍牙天線": lst(r["藍芽天線"]),
            "支援作業系統": lst(r["支援作業系統"]),
        },
    }
    records.append(rec)

# ---------- MCU ----------
for i, r in enumerate(load("mcu.json")):
    btp = lst(r["藍芽協議"])
    temps = [t for t in (temp_range(x) for x in lst(r["工作溫度"])) if t]
    flash = [k for k in (size_kb(x) for x in lst(r["Flash"])) if k]
    sram = [k for k in (size_kb(x) for x in lst(r["SRAM"])) if k]
    rec = {
        "id": f"mcu{i}",
        "type": "MCU",
        "model": r["模組名稱"],
        "chipset": r["晶片組"],
        "vendor": norm_vendor(r["製造商"]),
        "core": r["MCU core"],
        "proto": norm_protos(lst(r["Wi-Fi 協議"])),
        "band": norm_bands(lst(r["Wi-Fi頻段"])),
        "btVer": bt_version(btp),
        "btMode": bt_modes_mcu(btp),
        "pkg": r["封裝類型"],
        "size": r["尺寸"],
        "temps": temps,
        "certs": norm_certs(lst(r["認證"])),
        "mcuIf": norm_ifaces(lst(r["接口類型"])),  # MCU: peripheral interfaces (接口類型)
        "rate": rate_mbps(r["最高速率"]),
        "flash": max(flash) if flash else None,
        "sram": max(sram) if sram else None,
        "psram": bool(r["pSRAM"]),
        "ant": mcu_antenna(lst(r["天線類型"])),
        "raw": {
            "無線協議": lst(r["Wi-Fi 協議"]),
            "頻段": lst(r["Wi-Fi頻段"]),
            "藍牙協議": btp,
            "藍牙模式": bt_modes_mcu(btp),
            "工作溫度": lst(r["工作溫度"]),
            "最高速率": r["最高速率"],
            "認證": lst(r["認證"]),
            "Flash": lst(r["Flash"]),
            "SRAM": lst(r["SRAM"]),
            "pSRAM": lst(r["pSRAM"]),
            "ROM": r["ROM"],
            "接口類型": lst(r["接口類型"]),
            "天線類型": lst(r["天線類型"]),
        },
    }
    records.append(rec)

out_path.write_text(json.dumps(records, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(f"wrote {len(records)} records -> {out_path}")
