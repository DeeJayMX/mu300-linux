#!/usr/bin/env python3
"""Read-only U30 Air radio dashboard with JSON, Server-Sent Events and a manual operator scan."""

import argparse
import json
import os
import re
import subprocess
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
MOBILE_DATA = os.environ.get("MU300_MOBILE_DATA", "/opt/mu300/bin/mobile-data")
MU300_API = os.environ.get("MU300_API", "/opt/mu300/bin/mu300-api")
MU300_POWER = os.environ.get("MU300_POWER", "/opt/mu300/bin/mu300-power")
POWER_CONFIG = Path(os.environ.get("MU300_POWER_CONFIG", "/etc/mu300/power.conf"))
USB_PD_CONFIG = Path(os.environ.get("MU300_USB_PD_CONFIG", "/etc/mu300/usb-pd"))
TYPEC_DIR = Path(os.environ.get("MU300_TYPEC_DIR", "/sys/class/typec"))
LOCK_CACHE = Path(os.environ.get("MU300_LOCK_CACHE", "/run/unisoc-modem/lock.json"))
POWER_SUPPLY_DIR = Path(os.environ.get("MU300_POWER_SUPPLY_DIR", "/sys/class/power_supply"))
THERMAL_DIR = Path(os.environ.get("MU300_THERMAL_DIR", "/sys/class/thermal"))
THERMAL_ALARM = Path(os.environ.get("MU300_THERMAL_ALARM", "/run/mu300/thermal-alarm"))
OPERATOR_NAMES = {
    "20801": "Orange",
    "20810": "SFR",
    "20815": "Free",
    "20816": "Free",
    "20820": "Bouygues Telecom",
}
ACT_NAMES = {
    0: "2G",
    1: "2G",
    2: "3G",
    3: "2G",
    4: "3G",
    5: "3G",
    6: "3G",
    7: "4G LTE",
    11: "5G",
    12: "5G",
    13: "5G NSA",
    16: "4G LTE",
}
LTE_EARFCN_RANGES = (
    (1, 0, 599), (2, 600, 1199), (3, 1200, 1949), (4, 1950, 2399),
    (5, 2400, 2649), (7, 2750, 3449), (8, 3450, 3799),
    (12, 5010, 5179), (13, 5180, 5279), (17, 5730, 5849),
    (20, 6150, 6449), (28, 9210, 9659), (34, 36200, 36349),
    (38, 37750, 38249), (39, 38250, 38649), (40, 38650, 39649),
    (41, 39650, 41589), (42, 41590, 43589), (43, 43590, 45589),
    (66, 66436, 67335),
)
NR_ARFCN_RANGES = (
    (1, 422000, 434000), (3, 361000, 376000), (5, 173800, 178800),
    (7, 420000, 432000), (8, 185000, 192000), (20, 149200, 151200),
    (28, 151600, 160600), (38, 514000, 524000), (40, 460000, 480000),
    (41, 499200, 537999), (71, 123400, 130400), (78, 620000, 653333),
    (77, 620000, 680000),
)
LTE_FREQUENCY_BASE = {
    1: (2110, 0), 2: (1930, 600), 3: (1805, 1200), 4: (2110, 1950),
    5: (869, 2400), 7: (2620, 2750), 8: (925, 3450), 12: (729, 5010),
    17: (734, 5730), 20: (791, 6150), 28: (758, 9210), 34: (2010, 36200),
    38: (2570, 37750), 39: (1880, 38250), 40: (2300, 38650),
    41: (2496, 39650), 42: (3400, 41590), 43: (3600, 43590), 66: (2110, 66436),
}


def modem_at(command, timeout=4):
    proc = subprocess.run(
        [MOBILE_DATA, "at", command, str(timeout)],
        capture_output=True,
        text=True,
        timeout=timeout + 8,
        check=False,
    )
    return proc.stdout


def command_output(args, timeout=3):
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return proc.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def api_call(method, payload=None, timeout=35):
    proc = subprocess.run(
        [MU300_API, method],
        input=json.dumps(payload or {}, ensure_ascii=False),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    try:
        return json.loads(proc.stdout)
    except ValueError as error:
        raise RuntimeError(proc.stderr.strip() or "mu300-api n’a pas répondu en JSON") from error


def engineering_parts(text):
    for line in text.splitlines():
        line = line.strip()
        if "-" not in line or line.startswith("AT"):
            continue
        line = line.replace(",-", ",+").replace("--", "-+")
        if line.startswith("-"):
            line = "+" + line[1:]
        return line.split("-")
    return []


def scalar(token):
    value = token.split(",", 1)[0].strip()
    if not value:
        return None
    try:
        if value.startswith("+"):
            return -float(value[1:])
        return float(value)
    except ValueError:
        return None


def integer(token):
    value = scalar(token)
    return int(value) if value is not None else None


def centi(token):
    value = scalar(token)
    return round(value / 100, 1) if value is not None else None


def lte_band(earfcn):
    for band, low, high in LTE_EARFCN_RANGES:
        if low <= earfcn <= high:
            return band
    return None


def nr_band(arfcn):
    for band, low, high in NR_ARFCN_RANGES:
        if low <= arfcn <= high:
            return band
    return None


def cell_frequency(cell):
    arfcn = cell.get("arfcn")
    if arfcn is None:
        return None
    if cell.get("rat") == "nr":
        if arfcn <= 599999:
            return round(arfcn * 0.005, 1)
        if arfcn <= 2016666:
            return round(3000 + (arfcn - 600000) * 0.015, 1)
        return round(24250 + (arfcn - 2016666) * 0.06, 1)
    base = LTE_FREQUENCY_BASE.get(cell.get("band"))
    if not base:
        return None
    low, offset = base
    return round(low + (arfcn - offset) * 0.1, 1)


def parse_cops(text):
    match = re.search(r'\+COPS:\s*(\d+),(\d+),"([^"]*)",(\d+)', text)
    if not match:
        return None
    mode, fmt, plmn, act = match.groups()
    return {
        "selection": "auto" if mode == "0" else "manual" if mode == "1" else mode,
        "format": int(fmt),
        "plmn": plmn,
        "operator": OPERATOR_NAMES.get(plmn, plmn or "Inconnu"),
        "act": int(act),
        "connection": ACT_NAMES.get(int(act), f"Radio (AcT {act})"),
    }


def parse_registration(text, command):
    match = re.search(
        rf'\+{command}:\s*(\d+),(\d+)(?:,"([^"]*)","([^"]*)",(\d+))?', text
    )
    if not match:
        return None
    _, status, tac, cell, act = match.groups()
    return {
        "registered": int(status) in (1, 5, 9, 10),
        "status": int(status),
        "tac": tac,
        "cell_id": cell,
        "act": int(act) if act is not None else None,
    }


def parse_cesq(text):
    match = re.search(r"\+CESQ:\s*([^\r\n]+)", text)
    if not match:
        return {}
    fields = [field.strip() for field in match.group(1).split(",")]
    try:
        rsrq = int(fields[4])
        rsrp = int(fields[5])
    except (IndexError, ValueError):
        return {}
    result = {}
    if 0 <= rsrp <= 97:
        result["rsrp"] = rsrp - 140
    if 0 <= rsrq <= 34:
        result["rsrq"] = round(-19.5 + rsrq * 0.5, 1)
    return result


def parse_cced_timing_advance(text):
    match = re.search(r"\+CCED:\s*([^\r\n]+)", text)
    if not match:
        return None
    fields = [field.strip() for field in match.group(1).split(",")]
    if len(fields) != 8:
        return None
    try:
        timing_advance = int(fields[7])
    except ValueError:
        return None
    return timing_advance if 0 <= timing_advance <= 1282 else None


def percent(token):
    value = scalar(token)
    return round(value / 100, 2) if value is not None and 0 <= value <= 10000 else None


def mcs_histogram(token):
    try:
        values = [int(value.strip()) for value in token.split(",")]
    except ValueError:
        return None
    if not values or any(value < 0 for value in values) or not any(values):
        return None
    return values


def dominant_mcs(histogram):
    return max(range(len(histogram)), key=histogram.__getitem__) if histogram else None


def parse_lte_phy(text):
    result = {
        "sinr": None, "ul_mcs": None, "dl_mcs": None, "ul_bler": None, "dl_bler": None,
        "ul_mcs_histogram": None, "dl_mcs_histogram": None,
    }
    parts = engineering_parts(text)
    if len(parts) < 7:
        return result
    sinr = scalar(parts[2])
    uplink = mcs_histogram(parts[3])
    downlink = mcs_histogram(parts[4])
    result.update({
        "sinr": round(sinr / 100, 1) if sinr is not None and -2000 <= sinr <= 4000 else None,
        "ul_mcs": dominant_mcs(uplink),
        "dl_mcs": dominant_mcs(downlink),
        "ul_bler": percent(parts[5]),
        "dl_bler": percent(parts[6]),
        "ul_mcs_histogram": uplink,
        "dl_mcs_histogram": downlink,
    })
    return result


def parse_lte_serving(text, phy_text=""):
    parts = engineering_parts(text)
    if len(parts) < 5:
        return None
    band = integer(parts[0])
    earfcn = integer(parts[1])
    pci = integer(parts[2])
    if not earfcn and not pci:
        return None
    widths = {0: 1.4, 1: 3, 2: 5, 3: 10, 4: 15, 5: 20}
    bandwidths = []
    if len(parts) > 7:
        for value in parts[7].split(","):
            width = widths.get(integer(value))
            if width is not None and width not in bandwidths:
                bandwidths.append(width)
    return {
        "rat": "lte",
        "role": "serving",
        "band": band or lte_band(earfcn),
        "arfcn": earfcn,
        "pci": pci,
        "rsrp": centi(parts[3]),
        "rsrq": centi(parts[4]),
        "bandwidths_mhz": bandwidths,
        "distance_km": None,
        **parse_lte_phy(phy_text),
    }


def parse_nr_serving(text):
    parts = engineering_parts(text)
    if len(parts) < 5:
        return None
    band = integer(parts[0])
    arfcn = integer(parts[1])
    pci = integer(parts[2])
    if not arfcn and not pci:
        return None
    bandwidth = integer(parts[7]) if len(parts) > 7 else None
    uplink_mcs = integer(parts[16]) if len(parts) > 16 else None
    downlink_mcs = integer(parts[17]) if len(parts) > 17 else None
    return {
        "rat": "nr",
        "role": "serving",
        "band": band or nr_band(arfcn),
        "arfcn": arfcn,
        "pci": pci,
        "rsrp": centi(parts[3]),
        "rsrq": centi(parts[4]),
        "sinr": centi(parts[15]) if len(parts) > 15 else None,
        "bandwidth_mhz": bandwidth or None,
        "ul_mcs": uplink_mcs if uplink_mcs is not None and 0 <= uplink_mcs <= 31 else None,
        "dl_mcs": downlink_mcs if downlink_mcs is not None and 0 <= downlink_mcs <= 31 else None,
        "ul_bler": percent(parts[18]) if len(parts) > 18 else None,
        "dl_bler": percent(parts[19]) if len(parts) > 19 else None,
        "distance_km": None,
    }


def parse_bearer_qos(text):
    match = re.search(r"\+CGEQOSRDP:\s*([^\r\n]+)", text)
    if not match:
        return None
    fields = [field.strip() for field in match.group(1).split(",")]
    if len(fields) < 8:
        return None
    try:
        cid, qci = int(fields[0]), int(fields[1])
        downlink, uplink = int(fields[6]), int(fields[7])
    except ValueError:
        return None
    usable = lambda value: value if 0 < value < 4294000 else None
    dl_kbps, ul_kbps = usable(downlink), usable(uplink)
    return {
        "cid": cid,
        "qci": qci,
        "dl_mbps": round(dl_kbps / 1000, 1) if dl_kbps is not None else None,
        "ul_mbps": round(ul_kbps / 1000, 1) if ul_kbps is not None else None,
        "raw_dl_kbps": downlink,
        "raw_ul_kbps": uplink,
    }


def parse_lte_neighbors(text):
    cells = []
    pattern = re.compile(r"(?:^|-)(\d+),(\d+),(-?\d+),(-?\d+),")
    for line in text.splitlines():
        if "," not in line or line.startswith("AT"):
            continue
        for match in pattern.finditer(line.strip()):
            earfcn, pci = int(match.group(1)), int(match.group(2))
            if not earfcn and not pci:
                continue
            cells.append({
                "rat": "lte",
                "role": "neighbor",
                "band": lte_band(earfcn),
                "arfcn": earfcn,
                "pci": pci,
                "rsrp": round(int(match.group(3)) / 100, 1),
                "rsrq": round(int(match.group(4)) / 100, 1),
                "sinr": None,
                "distance_km": None,
            })
    return cells


def parse_nr_neighbors(text):
    match = re.search(r"\+SPQ5GNCELLEX:\s*([^\r\n]+)", text)
    if not match:
        return []
    fields = [field.strip() for field in match.group(1).split(",") if field.strip()]
    try:
        count = int(fields[8])
    except (IndexError, ValueError):
        return []
    cells = []
    for index in range(min(count, 8)):
        start = 9 + index * 8
        values = fields[start:start + 8]
        if len(values) < 6:
            break
        try:
            arfcn, pci = int(values[0]), int(values[1])
            if not arfcn and not pci:
                continue
            cells.append({
                "rat": "nr",
                "role": "neighbor",
                "band": nr_band(arfcn),
                "arfcn": arfcn,
                "pci": pci,
                "rsrp": round(int(values[2]) / 100, 1),
                "rsrq": round(int(values[3]) / 100, 1),
                "sinr": round(int(values[4]) / 100, 1),
                "distance_km": None,
            })
        except ValueError:
            continue
    return cells


def parse_operator_scan(text):
    operators = []
    pattern = re.compile(r'\((\d),"([^"]*)","([^"]*)","(\d+)",(\d+)\)')
    for match in pattern.finditer(text):
        status, long_name, short_name, plmn, act = match.groups()
        status = int(status)
        operators.append({
            "plmn": plmn,
            "name": long_name or short_name or OPERATOR_NAMES.get(plmn, plmn),
            "act": int(act),
            "technology": ACT_NAMES.get(int(act), f"AcT {act}"),
            "status": {0: "unknown", 1: "available", 2: "current", 3: "forbidden"}.get(status, "unknown"),
        })
    return operators


def signal_quality(rsrp):
    if rsrp is None:
        return "unknown"
    if rsrp >= -85:
        return "excellent"
    if rsrp >= -95:
        return "good"
    if rsrp >= -105:
        return "fair"
    if rsrp >= -115:
        return "weak"
    return "very weak"


def sysfs_text(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def sysfs_int(path):
    try:
        return int(sysfs_text(path))
    except ValueError:
        return None


def sysfs_int_with_unit(path):
    match = re.match(r"(-?[0-9]+)", sysfs_text(path))
    return int(match.group(1)) if match else None


def thermal_value(name):
    value = sysfs_int(THERMAL_DIR / name / "temp")
    return round(value / 1000, 1) if value is not None else None


def charge_limit_snapshot():
    values = {}
    try:
        for line in POWER_CONFIG.read_text(encoding="utf-8").splitlines():
            match = re.fullmatch(r"(CHARGE_TO|RESUME_AT)=(0|[1-9][0-9]?|100)", line)
            if match:
                values[match.group(1)] = int(match.group(2))
    except OSError:
        pass

    limit = values.get("CHARGE_TO", 100)
    configured_resume = values.get("RESUME_AT", 0)
    resume = configured_resume if 0 < configured_resume < limit else max(5, limit - 5)
    if limit == 0 or (limit == 100 and not configured_resume):
        resume = None
    return {"limit_percent": limit, "resume_percent": resume}


def typec_selected_role(path):
    value = sysfs_text(path)
    match = re.search(r"\[([^]]+)\]", value)
    return (match.group(1) if match else value.split(" ", 1)[0]) or None


def usb_pd_revision(path):
    value = sysfs_text(path)
    if not value:
        return None
    try:
        revision = int(value, 0)
        minor = revision & 0xff
        return f"{(revision >> 8) & 0xff}.{(minor >> 4) * 10 + (minor & 0xf)}"
    except ValueError:
        return value


def typec_driver_name(port):
    try:
        return (port / "device" / "driver").resolve().name
    except OSError:
        return ""


def pd_source_offers(partner):
    offers = []
    root = partner / "usb_power_delivery" / "source-capabilities"
    for capability in sorted(root.glob("*")):
        if not capability.is_dir() or ":" not in capability.name:
            continue
        kind = capability.name.split(":", 1)[1]
        voltage = sysfs_int_with_unit(capability / "voltage")
        current = sysfs_int_with_unit(capability / "maximum_current")
        minimum = sysfs_int_with_unit(capability / "minimum_voltage")
        maximum = sysfs_int_with_unit(capability / "maximum_voltage")
        if kind == "fixed_supply" and voltage is not None and current is not None:
            offers.append(f"{voltage / 1000:g} V · {current / 1000:g} A")
        elif kind == "programmable_supply" and minimum is not None and maximum is not None and current is not None:
            offers.append(f"PPS {minimum / 1000:g}–{maximum / 1000:g} V · {current / 1000:g} A")
    return offers


def usb_pd_snapshot():
    try:
        configured = USB_PD_CONFIG.read_text(encoding="utf-8").strip() == "on"
    except OSError:
        configured = False
    state = {
        "configured": configured,
        "enabled": False,
        "data_role": None,
        "power_role": None,
        "revision": None,
        "contract": None,
        "offers": [],
    }
    for port in sorted(TYPEC_DIR.glob("port*")):
        if typec_driver_name(port) != "ump9620-tcpc":
            continue
        if not (port / "data_role").exists() or not (port / "power_role").exists():
            continue
        state.update({
            "enabled": True,
            "data_role": typec_selected_role(port / "data_role"),
            "power_role": typec_selected_role(port / "power_role"),
            "revision": usb_pd_revision(port / "usb_power_delivery_revision"),
        })
        for supply in sorted(port.glob("device/power_supply/tcpm-source-psy-*")):
            if sysfs_int(supply / "online") != 1:
                continue
            voltage = sysfs_int(supply / "voltage_now")
            current = sysfs_int(supply / "current_max")
            if current is None:
                current = sysfs_int(supply / "current_now")
            if voltage is not None and current is not None:
                state["contract"] = {
                    "voltage_v": voltage / 1000000,
                    "current_a": current / 1000000,
                    "usb_type": typec_selected_role(supply / "usb_type"),
                }
            break
        state["offers"] = pd_source_offers(TYPEC_DIR / f"{port.name}-partner")
        break
    return state


def set_charge_limit(limit):
    proc = subprocess.run(
        [MU300_POWER, "charge-limit", str(limit)],
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "Le réglage de charge a échoué")
    return {"ok": True, "charge_limit": charge_limit_snapshot()}


def system_snapshot():
    battery = {"present": False}
    for supply in sorted(POWER_SUPPLY_DIR.glob("*")):
        if sysfs_text(supply / "type") != "Battery" or sysfs_int(supply / "present") == 0:
            continue
        voltage = sysfs_int(supply / "voltage_now")
        current = sysfs_int(supply / "current_now")
        charge = sysfs_int(supply / "charge_now")
        full = sysfs_int(supply / "charge_full_design") or sysfs_int(supply / "charge_full")
        remaining = sysfs_int(supply / "time_to_empty_now")
        if remaining is not None and remaining > 0:
            autonomy = round(remaining / 60)
        elif sysfs_text(supply / "status").lower() == "discharging" and current is not None and current < -10000 and charge and charge > 0:
            autonomy = round(charge / -current * 60)
        else:
            autonomy = None
        capacity = sysfs_int(supply / "capacity")
        temp = sysfs_int(supply / "temp")
        battery = {
            "present": True,
            "capacity": capacity if capacity is not None and 0 <= capacity <= 100 else None,
            "status": sysfs_text(supply / "status") or None,
            "health": sysfs_text(supply / "health") or None,
            "voltage_v": round(voltage / 1000000, 3) if voltage is not None else None,
            "current_ma": round(current / 1000, 1) if current is not None else None,
            "power_w": round(abs(voltage * current) / 1000000000000, 2) if voltage is not None and current is not None else None,
            "charge_mah": round(charge / 1000) if charge is not None else None,
            "charge_full_mah": round(full / 1000) if full is not None else None,
            "autonomy_minutes": autonomy,
            "temp_c": round(temp / 10, 1) if temp is not None else None,
        }
        break

    usb_present = False
    usb_input_limit_ma = None
    usb_charger_type = None
    for supply in sorted(POWER_SUPPLY_DIR.glob("*")):
        if sysfs_text(supply / "type") not in ("USB", "Mains") or sysfs_int(supply / "online") != 1:
            continue
        usb_present = True
        usb_charger_type = typec_selected_role(supply / "usb_type")
        limit = sysfs_int(supply / "input_current_limit")
        if limit is not None and limit >= 0:
            usb_input_limit_ma = round(limit / 1000)
        break

    zones = []
    for zone in sorted(THERMAL_DIR.glob("thermal_zone*")):
        value = thermal_value(zone.name)
        if value is not None:
            zones.append({"name": sysfs_text(zone / "type") or zone.name, "value": value})
    by_name = {zone["name"]: zone["value"] for zone in zones}
    nr = [zone["value"] for zone in zones if zone["name"] in ("nr0-thmzone", "nr1-thmzone", "nr-thmzone")]
    temperatures = {
        "soc": by_name.get("soc-thmzone"),
        "cpu": by_name.get("apcpu1-thmzone"),
        "gpu": by_name.get("gpu-thmzone"),
        "modem_lte": by_name.get("lte-thmzone"),
        "modem_nr": max(nr) if nr else None,
        "charger": by_name.get("chg-thmzone"),
        "board": by_name.get("board-thmzone"),
        "battery": battery.get("temp_c"),
        "hottest": max(zones, key=lambda zone: zone["value"]) if zones else None,
    }
    return {
        "battery": battery,
        "temperatures": temperatures,
        "thermal_alarm": THERMAL_ALARM.exists(),
        "charge_limit": charge_limit_snapshot(),
        "usb_present": usb_present,
        "usb_input_limit_ma": usb_input_limit_ma,
        "usb_charger_type": usb_charger_type,
        "usb_pd": usb_pd_snapshot(),
    }


class RadioCollector:
    def __init__(self, runner=modem_at):
        self.runner = runner

    def snapshot(self):
        cops_text = self.runner("AT+COPS?")
        cereg_text = self.runner("AT+CEREG?")
        c5greg_text = self.runner("AT+C5GREG?")
        cesq_text = self.runner("AT+CESQ")
        lte_text = self.runner("AT+SPENGMD=0,6,0")
        lte_phy_text = self.runner("AT+SPENGMD=0,0,6")
        nr_text = self.runner("AT+SPENGMD=0,14,1")
        lte_neighbors_text = self.runner("AT+SPENGMD=0,6,6")
        nr_neighbors_text = self.runner("AT+SPQ5GNCELLEX")
        cced_text = self.runner("AT+CCED=0,1")

        cops = parse_cops(cops_text) or {
            "selection": None, "plmn": None, "operator": "Modem indisponible",
            "act": None, "connection": "Indisponible",
        }
        registration = parse_registration(cereg_text, "CEREG")
        registration5 = parse_registration(c5greg_text, "C5GREG")
        lte = parse_lte_serving(lte_text, lte_phy_text)
        nr = parse_nr_serving(nr_text)
        timing_advance = parse_cced_timing_advance(cced_text)
        if lte and registration:
            lte["cell_id"] = registration["cell_id"]
            lte["tac"] = registration["tac"]
            try:
                eci = int(registration["cell_id"], 16)
                lte["enodeb_id"] = eci >> 8
                lte["sector_id"] = eci & 0xff
            except (TypeError, ValueError):
                pass
        if lte and timing_advance is not None:
            lte["timing_advance"] = timing_advance
            lte["distance_km"] = round(timing_advance * 0.078125, 3)
        cells = [cell for cell in (nr, lte) if cell]
        seen = {(cell["rat"], cell["arfcn"], cell["pci"]) for cell in cells}
        for cell in parse_nr_neighbors(nr_neighbors_text) + parse_lte_neighbors(lte_neighbors_text):
            key = (cell["rat"], cell["arfcn"], cell["pci"])
            if key not in seen:
                cells.append(cell)
                seen.add(key)
        for cell in cells:
            cell["frequency_mhz"] = cell_frequency(cell)

        signal = parse_cesq(cesq_text)
        for cell in cells:
            if cell["role"] == "serving" and cell["rsrp"] is not None:
                signal = {"rsrp": cell["rsrp"], "rsrq": cell["rsrq"], "sinr": cell["sinr"]}
                break
        signal["quality"] = signal_quality(signal.get("rsrp"))

        lock = {}
        try:
            lock = json.loads(LOCK_CACHE.read_text())
        except (OSError, ValueError):
            output = command_output(["/usr/libexec/unisoc-modem/lock", "get", "fresh"], timeout=20)
            try:
                lock = json.loads(output)
            except ValueError:
                pass
        address = command_output(["ip", "-4", "-o", "addr", "show", "dev", "sipa_eth0"])
        address_match = re.search(r"inet\s+(\S+)", address)
        interface_match = re.search(r"\bsipa_eth([0-7])\b", address)
        bearer = None
        if address_match and interface_match:
            cid = int(interface_match.group(1)) + 1
            bearer = parse_bearer_qos(self.runner(f"AT+CGEQOSRDP={cid}"))
        tailscale = command_output(["tailscale", "ip", "-4"])
        try:
            wifi = api_call("wifi.get", {}, timeout=10)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            wifi = {"ok": False, "error": str(error)}
        try:
            wifi_client = api_call("wificlient.status", {}, timeout=10)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            wifi_client = {"ok": False, "error": str(error)}
        registered = bool(
            (registration and registration["registered"]) or
            (registration5 and registration5["registered"])
        )
        return {
            "ok": bool(parse_cops(cops_text)),
            "updated": datetime.now(timezone.utc).isoformat(),
            "network": {
                **cops,
                "registered": registered,
                "registration": registration,
                "registration5": registration5,
                "mode": lock.get("mode", {}).get("label"),
                "endc": lock.get("endc") == "1",
                "cell_locks": lock.get("cells", []),
                "nr_bands": {
                    "supported": [int(band) for band in lock.get("caps", {}).get("nr", "").split(",") if band.isdigit()],
                    "locked": [int(band) for band in lock.get("nr", {}).get("locked", "").split(",") if band.isdigit()],
                },
                "address": address_match.group(1) if address_match else None,
            },
            "signal": signal,
            "cells": cells,
            "bearer": bearer,
            "location": {
                "available": lte is not None and timing_advance is not None,
                "timing_advance": timing_advance if lte is not None else None,
                "distance_m": round(timing_advance * 78.125) if lte is not None and timing_advance is not None else None,
                "resolution_m": 78.125,
                "message": (
                    "Distance estimée jusqu’à la cellule LTE d’après son Timing Advance. "
                    "Pas de quantification : 78,125 m ; ce n’est ni une position GPS ni une distance vers la cellule NR."
                ) if lte is not None and timing_advance is not None else
                "Timing Advance LTE actuellement indisponible. Le RSRP seul ne donne pas une distance fiable.",
            },
            "tailscale": {"ip": tailscale or None},
            "wifi": wifi,
            "wifi_client": wifi_client,
            "system": system_snapshot(),
        }


class RadioService:
    def __init__(self, interval=5, system_interval=1, runner=modem_at):
        self.interval = interval
        self.system_interval = system_interval
        self.runner = runner
        self.collector = RadioCollector(runner)
        self.condition = threading.Condition()
        self.state = {
            "ok": False,
            "updated": None,
            "network": {"operator": "Initialisation", "connection": "Lecture du modem"},
            "signal": {}, "cells": [],
            "operators": {"state": "idle", "items": [], "updated": None, "error": None},
            "wifi": {"ok": False, "error": "Lecture du hotspot en cours"},
            "system": {"battery": {"present": False}, "temperatures": {}, "thermal_alarm": False, "usb_present": False, "usb_input_limit_ma": None, "usb_charger_type": None, "usb_pd": {"configured": False, "enabled": False, "data_role": None, "power_role": None, "revision": None, "contract": None, "offers": []}},
        }
        self.version = 0
        self.stop_event = threading.Event()
        self.scan_lock = threading.Lock()
        self.threads = []

    def start(self):
        system = threading.Thread(target=self.system_loop, name="system-collector", daemon=True)
        system.start()
        self.threads.append(system)
        collector = threading.Thread(target=self.collect_loop, name="radio-collector", daemon=True)
        collector.start()
        self.threads.append(collector)

    def stop(self):
        self.stop_event.set()
        with self.condition:
            self.condition.notify_all()

    def publish(self, state):
        with self.condition:
            self.state = state
            self.version += 1
            self.condition.notify_all()

    def current(self):
        with self.condition:
            return self.state, self.version

    def wait_for(self, known_version, timeout=15):
        with self.condition:
            if self.version == known_version:
                self.condition.wait(timeout)
            return self.state, self.version

    def collect_system_once(self):
        system = system_snapshot()
        current, _ = self.current()
        state = dict(current)
        state["system"] = system
        self.publish(state)

    def system_loop(self):
        while not self.stop_event.is_set():
            self.collect_system_once()
            self.stop_event.wait(self.system_interval)

    def collect_once(self):
        try:
            state = self.collector.snapshot()
            current, _ = self.current()
            state["operators"] = current["operators"]
            self.publish(state)
        except Exception as error:
            state, _ = self.current()
            state = dict(state)
            state["ok"] = False
            state["error"] = str(error)
            self.publish(state)

    def collect_loop(self):
        while not self.stop_event.is_set():
            self.collect_once()
            self.stop_event.wait(self.interval)

    def start_scan(self):
        if not self.scan_lock.acquire(blocking=False):
            return False
        thread = threading.Thread(target=self.scan_loop, name="operator-scan", daemon=True)
        thread.start()
        self.threads.append(thread)
        return True

    def scan_loop(self):
        state, _ = self.current()
        operators = {"state": "scanning", "items": state["operators"]["items"],
                     "updated": state["operators"].get("updated"), "error": None}
        state = dict(state)
        state["operators"] = operators
        self.publish(state)
        try:
            output = self.runner("AT+COPS=?", 99)
            items = parse_operator_scan(output)
            if "OK" not in output:
                raise RuntimeError("Le modem n’a pas terminé le scan.")
            operators = {"state": "done", "items": items,
                         "updated": datetime.now(timezone.utc).isoformat(), "error": None}
        except Exception as error:
            operators = {**operators, "state": "error", "error": str(error)}
        finally:
            state, _ = self.current()
            state = dict(state)
            state["operators"] = operators
            self.publish(state)
            self.scan_lock.release()


class DashboardHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    service = None
    content_types = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/index.html": ("index.html", "text/html; charset=utf-8"),
        "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        "/styles.css": ("styles.css", "text/css; charset=utf-8"),
        "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    }

    def log_message(self, fmt, *args):
        if self.path not in ("/api/state", "/events"):
            super().log_message(fmt, *args)

    def common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'")

    def send_json(self, value, status=200):
        data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.common_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_static(self, path):
        name, content_type = self.content_types[path]
        data = (ROOT / name).read_bytes()
        self.send_response(200)
        self.common_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in self.content_types:
            self.send_static(path)
        elif path == "/api/state":
            self.send_json(self.service.current()[0])
        elif path == "/healthz":
            self.send_json({"ok": True})
        elif path == "/events":
            self.send_events()
        else:
            self.send_json({"error": "Not found"}, 404)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 16384:
                raise ValueError("Invalid request size")
            if not length:
                return {}
            return json.loads(self.rfile.read(length).decode())
        except (ValueError, UnicodeDecodeError) as error:
            raise ValueError("Invalid JSON") from error

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/scan", "/api/wifi/power", "/api/wifi/settings", "/api/wifi/client", "/api/radio/bands", "/api/system/charge-limit"):
            self.send_json({"error": "Not found"}, 404)
            return
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            self.send_json({"error": "Bad origin"}, 403)
            return
        if path == "/api/scan":
            if self.service.start_scan():
                self.send_json({"ok": True, "started": True}, 202)
            else:
                self.send_json({"ok": False, "error": "Scan already running"}, 409)
            return
        try:
            payload = self.read_json()
            if path == "/api/wifi/power":
                if payload.get("state") not in ("on", "off") or set(payload) != {"state"}:
                    raise ValueError("Invalid Wi-Fi state")
                result = api_call("wifi.power", payload)
            elif path == "/api/wifi/settings":
                allowed = {"ssid", "password", "band", "channel", "hidden"}
                if not payload or set(payload) - allowed:
                    raise ValueError("Invalid Wi-Fi settings")
                result = api_call("wifi.set", payload)
            elif path == "/api/wifi/client":
                action = payload.get("action")
                if action == "leave" and set(payload) == {"action"}:
                    result = api_call("wificlient.leave", {})
                elif action == "join" and not set(payload) - {"action", "ssid", "password", "open"}:
                    ssid = payload.get("ssid")
                    if not isinstance(ssid, str) or not ssid:
                        raise ValueError("Invalid Wi-Fi network")
                    request = {"ssid": ssid}
                    if payload.get("open") is True:
                        request["open"] = True
                    elif isinstance(payload.get("password"), str) and payload["password"]:
                        request["password"] = payload["password"]
                    else:
                        raise ValueError("Password or open network required")
                    result = api_call("wificlient.join", request)
                else:
                    raise ValueError("Invalid Wi-Fi client request")
            elif path == "/api/system/charge-limit":
                limit = payload.get("limit")
                if set(payload) != {"limit"} or not isinstance(limit, int) or isinstance(limit, bool) or not 0 <= limit <= 100:
                    raise ValueError("Invalid charge limit")
                result = set_charge_limit(limit)
            else:
                bands = payload.get("bands")
                if not isinstance(bands, list) or any(not isinstance(band, int) or isinstance(band, bool) or band < 1 or band > 86 for band in bands):
                    raise ValueError("Invalid NR bands")
                if len(set(bands)) != len(bands):
                    raise ValueError("Duplicate NR band")
                state, _ = self.service.current()
                supported = set(state.get("network", {}).get("nr_bands", {}).get("supported", []))
                if any(band not in supported for band in bands):
                    raise ValueError("Band not supported by this modem")
                result = api_call("lock.set", {"kind": "nr", "val": ",".join(str(band) for band in bands)})
            self.send_json(result, 200 if result.get("ok") else 400)
        except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            self.send_json({"ok": False, "error": str(error)}, 400)

    def send_events(self):
        self.send_response(200)
        self.common_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        known = -1
        try:
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            while not self.service.stop_event.is_set():
                state, version = self.service.wait_for(known, 15)
                if version == known:
                    payload = ": heartbeat\n\n"
                else:
                    data = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
                    payload = f"event: radio\ndata: {data}\n\n"
                    known = version
                self.wfile.write(payload.encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            self.close_connection = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=os.environ.get("MU300_DASHBOARD_HOST", "192.168.78.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MU300_DASHBOARD_PORT", "8080")))
    parser.add_argument("--interval", type=float, default=float(os.environ.get("MU300_DASHBOARD_INTERVAL", "5")))
    parser.add_argument("--system-interval", type=float, default=float(os.environ.get("MU300_DASHBOARD_SYSTEM_INTERVAL", "1")))
    parser.add_argument("--once", action="store_true", help="Print one modem reading as JSON and exit")
    args = parser.parse_args()
    if args.once:
        print(json.dumps(RadioCollector().snapshot(), ensure_ascii=False, indent=2))
        return

    service = RadioService(interval=args.interval, system_interval=args.system_interval)
    DashboardHandler.service = service
    server = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    server.daemon_threads = True
    service.start()
    print(f"U30 Air radio dashboard listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        service.stop()
        server.server_close()


if __name__ == "__main__":
    main()
