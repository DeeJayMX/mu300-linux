"""U30 Air radio dashboard: captured Unisoc replies, JSON API and Server-Sent Events."""
import http.client
import importlib.util
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from helpers import TOP

sys.dont_write_bytecode = True
MODULE = TOP / "rootfs/overlay/opt/mu300/radio-dashboard/server.py"
SPEC = importlib.util.spec_from_file_location("mu300_radio_dashboard", MODULE)
dashboard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dashboard)

LTE_SERVING = """7,3-3000,1300-171,480--9188,-8601--630,-660--12800,-12800-0,0-5,5-0,0--3146050,-1-102454,-1-3,-1-0,1-0,0,0-0-0-0-0-0-0-0-1--9479,-8601--9194,-8801-0-1-52647,52647-5,65535-1600,32767-600,32767-32767,32767-3612,2147483647-2200,0-0,0-0,0-0,0--6000,0--6300,0-0,3,13,208,1-0-0-0-0-0-0-0-0-0-0-0,0,0,0,0,0,0,0,0,0,0,0,0,0,0-1,1-0-0-0--642,-660--630,-568-22,0-21,0-0,0-0,0-0,0-0,0-0,0
OK
"""
NR_SERVING = """78,0-650400,0-102,0--9416,0--1084,0-0,0-0,0-0,0-0,0-0,0-0,0-0-0-0-1-567,0-24-22-0-4-1400-900-3-2-6-4-16--106-8-4-0-0-0-4-0,3,32,208,1-0,0,0,0-78,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0-0-0-0-0-2-8-0-0-0-0-0-719,183177-0-0-0-0--9487,0--9775,0--9987,0--9406,0--1218,0--1206,0--1275,0--1187,0-400,0-443,0-206,0-468,0-1,0
OK
"""
LTE_PHY = """255,255-255,255-2600,0-0,4,20,0,0-0,0,8,60,0-10,0-25,0
OK
"""
LTE_NEIGHBORS = """1300,380,-8740,-1643,16,2147483647,2,0,255,-1,-1,3-1300,361,-10400,-2495,16,2147483647,2,0,255,-1,-1,3-0,0,0,0,16,0,0,0,0,0,0,0
OK
"""
NR_NEIGHBORS = """+SPQ5GNCELLEX: 650400,102,-8538,-1079,664,0,0,0,1,650400,298,-9120,-1551,-426,0,0,0,
OK
"""
OPERATOR_SCAN = """+COPS: (2,"Orange F","Orange","20801",7),(1,"Orange F","Orange","20801",2),(1,"","","20816",7),(3,"F-Bouygues Telecom","BYTEL","20820",7),(3,"F-Bouygues Telecom","BYTEL","20820",2),(3,"F SFR","SFR","20810",7),(3,"F SFR","SFR","20810",2),(3,"Free","Free","20815",7),,(0-4),(0-2)
OK
"""


class Parsing(unittest.TestCase):
    def test_serving_cells(self):
        lte = dashboard.parse_lte_serving(LTE_SERVING)
        nr = dashboard.parse_nr_serving(NR_SERVING)
        self.assertEqual((lte["band"], lte["arfcn"], lte["pci"]), (7, 3000, 171))
        self.assertEqual((lte["rsrp"], lte["rsrq"]), (-91.9, -6.3))
        self.assertEqual((nr["band"], nr["arfcn"], nr["pci"]), (78, 650400, 102))
        self.assertEqual((nr["rsrp"], nr["rsrq"], nr["sinr"]), (-94.2, -10.8, 5.7))

    def test_phy_metrics_and_bearer_qos(self):
        lte = dashboard.parse_lte_serving(LTE_SERVING, LTE_PHY)
        nr = dashboard.parse_nr_serving(NR_SERVING)
        self.assertEqual(lte["bandwidths_mhz"], [20])
        self.assertIsNone(dashboard.parse_lte_serving(LTE_SERVING)["sinr"])
        self.assertEqual(lte["sinr"], 26.0)
        self.assertEqual((lte["ul_mcs"], lte["dl_mcs"]), (2, 3))
        self.assertEqual(lte["ul_mcs_histogram"], [0, 4, 20, 0, 0])
        self.assertEqual(lte["dl_mcs_histogram"], [0, 0, 8, 60, 0])
        self.assertEqual((lte["ul_bler"], lte["dl_bler"]), (0.1, 0.25))
        self.assertEqual((nr["ul_mcs"], nr["dl_mcs"]), (24, 22))
        self.assertEqual((nr["ul_bler"], nr["dl_bler"]), (0.0, 0.04))
        idle = dashboard.parse_lte_phy("255,255-255,255-0,0-0,0-0,0--44,0-0,0\nOK\n")
        self.assertEqual((idle["ul_mcs"], idle["dl_mcs"]), (None, None))
        self.assertEqual(idle["ul_bler"], None)
        qos = dashboard.parse_bearer_qos("+CGEQOSRDP: 1,8,0,0,0,0,4294000,4294000\nOK\n")
        self.assertEqual((qos["cid"], qos["qci"]), (1, 8))
        self.assertEqual((qos["dl_mbps"], qos["ul_mbps"]), (None, None))
        limited = dashboard.parse_bearer_qos("+CGEQOSRDP: 1,9,0,0,0,0,100000,20000\nOK\n")
        self.assertEqual((limited["dl_mbps"], limited["ul_mbps"]), (100.0, 20.0))

    def test_diagnostic_layout_references(self):
        html = (MODULE.parent / "index.html").read_text()
        script = (MODULE.parent / "app.js").read_text()
        ids = set(re.findall(r'id="([^"]+)"', html))
        references = set(re.findall(r'byId\("([^"]+)"\)', script))
        self.assertIn('data-page="diagnostics"', html)
        self.assertEqual(references - ids, set())

    def test_neighbours_and_n78_precedence(self):
        lte = dashboard.parse_lte_neighbors(LTE_NEIGHBORS)
        self.assertEqual([(c["band"], c["arfcn"], c["pci"], c["rsrp"]) for c in lte],
                         [(3, 1300, 380, -87.4), (3, 1300, 361, -104.0)])
        nr = dashboard.parse_nr_neighbors(NR_NEIGHBORS)
        self.assertEqual(len(nr), 1)
        self.assertEqual((nr[0]["band"], nr[0]["arfcn"], nr[0]["pci"]), (78, 650400, 298))
        self.assertEqual((nr[0]["rsrp"], nr[0]["rsrq"], nr[0]["sinr"]), (-91.2, -15.5, -4.3))
        self.assertEqual(dashboard.parse_lte_neighbors("0,0,0,0,16,0\nOK\n"), [])

    def test_operator_scan(self):
        operators = dashboard.parse_operator_scan(OPERATOR_SCAN)
        self.assertEqual(len(operators), 8)
        self.assertEqual((operators[0]["name"], operators[0]["status"], operators[0]["technology"]),
                         ("Orange F", "current", "4G LTE"))
        self.assertEqual({o["plmn"] for o in operators}, {"20801", "20816", "20820", "20810", "20815"})
        self.assertEqual({o["status"] for o in operators if o["plmn"] == "20820"}, {"forbidden"})

    def test_frequency_conversion(self):
        cases = [
            ({"rat": "nr", "arfcn": 650400}, 3756.0),
            ({"rat": "nr", "arfcn": 151600}, 758.0),
            ({"rat": "lte", "band": 7, "arfcn": 3000}, 2645.0),
            ({"rat": "lte", "band": 3, "arfcn": 1300}, 1815.0),
            ({"rat": "lte", "band": 1, "arfcn": 524}, 2162.4),
            ({"rat": "lte", "band": 20, "arfcn": 6150}, 791.0),
        ]
        for cell, expected in cases:
            self.assertEqual(dashboard.cell_frequency(cell), expected, cell)

    def test_current_radio_and_signal(self):
        cops = dashboard.parse_cops('+COPS: 0,2,"20801",13\r\nOK\r\n')
        self.assertEqual((cops["operator"], cops["connection"], cops["selection"]), ("Orange", "5G NSA", "auto"))
        self.assertEqual(dashboard.parse_cops('+COPS: 0,2,"20801",16')["connection"], "4G LTE")
        registration = dashboard.parse_registration('+CEREG: 2,1,"1A2B","01234567",13', "CEREG")
        self.assertTrue(registration["registered"])
        self.assertEqual((registration["cell_id"], registration["tac"]), ("01234567", "1A2B"))
        self.assertEqual(dashboard.parse_cesq("+CESQ: 99,99,255,255,23,55,255,255,255"),
                         {"rsrp": -85, "rsrq": -8.0})

    def test_cced_timing_advance(self):
        self.assertEqual(dashboard.parse_cced_timing_advance("+CCED: 208,01,792,26228230,0,6400,81,27\nOK\n"), 27)
        self.assertEqual(dashboard.parse_cced_timing_advance("+CCED: 208,01,790,25478145,0,3000,24,0\nOK\n"), 0)
        self.assertIsNone(dashboard.parse_cced_timing_advance("+CCED: 81,27\nOK\n"))
        self.assertIsNone(dashboard.parse_cced_timing_advance("+CCED: 208,01,790,25478145,0,3000,24,65535\nOK\n"))
        self.assertIsNone(dashboard.parse_cced_timing_advance("ERROR\n"))

    def test_system_power_and_temperatures(self):
        with tempfile.TemporaryDirectory() as tmp:
            power = Path(tmp) / "power"
            thermal = Path(tmp) / "thermal"
            supply = power / "sc27xx-fgu"
            supply.mkdir(parents=True)
            values = {
                "type": "Battery", "present": 1, "capacity": 64, "status": "Discharging",
                "health": "Good", "voltage_now": 3850000, "current_now": -500000,
                "charge_now": 2400000, "charge_full_design": 4050000, "temp": 321,
            }
            for name, value in values.items():
                (supply / name).write_text(f"{value}\n")
            charger = power / "bq256xx-charger"
            charger.mkdir()
            (charger / "type").write_text("USB\n")
            (charger / "online").write_text("1\n")
            (charger / "input_current_limit").write_text("2000000\n")
            (charger / "usb_type").write_text("Unknown SDP [DCP] CDP ACA PD\n")
            zones = {
                "soc-thmzone": 48250, "apcpu1-thmzone": 50000, "gpu-thmzone": 49000,
                "nr0-thmzone": 51000, "nr1-thmzone": 52000, "lte-thmzone": 47000,
                "chg-thmzone": 44000, "board-thmzone": 40000,
            }
            for index, (name, value) in enumerate(zones.items()):
                zone = thermal / f"thermal_zone{index}"
                zone.mkdir(parents=True)
                (zone / "type").write_text(name + "\n")
                (zone / "temp").write_text(f"{value}\n")
            alarm = Path(tmp) / "thermal-alarm"
            config = Path(tmp) / "power.conf"
            config.write_text("CHARGE_TO=60\nRESUME_AT=55\n")
            with patch.object(dashboard, "POWER_SUPPLY_DIR", power), patch.object(dashboard, "THERMAL_DIR", thermal), patch.object(dashboard, "THERMAL_ALARM", alarm), patch.object(dashboard, "POWER_CONFIG", config):
                state = dashboard.system_snapshot()
                self.assertFalse(state["thermal_alarm"])
                battery = state["battery"]
                self.assertEqual((battery["capacity"], battery["voltage_v"]), (64, 3.85))
                self.assertEqual((battery["current_ma"], battery["power_w"]), (-500.0, 1.93))
                self.assertEqual((battery["charge_mah"], battery["charge_full_mah"]), (2400, 4050))
                self.assertEqual(battery["autonomy_minutes"], 288)
                self.assertEqual(state["temperatures"]["soc"], 48.2)
                self.assertEqual(state["temperatures"]["cpu"], 50.0)
                self.assertEqual(state["temperatures"]["gpu"], 49.0)
                self.assertEqual(state["temperatures"]["modem_lte"], 47.0)
                self.assertEqual(state["temperatures"]["modem_nr"], 52.0)
                self.assertEqual(state["temperatures"]["charger"], 44.0)
                self.assertEqual(state["temperatures"]["board"], 40.0)
                self.assertEqual(state["temperatures"]["battery"], 32.1)
                self.assertEqual(state["temperatures"]["hottest"], {"name": "nr1-thmzone", "value": 52.0})
                self.assertEqual(state["charge_limit"], {"limit_percent": 60, "resume_percent": 55})
                self.assertTrue(state["usb_present"])
                self.assertEqual(state["usb_input_limit_ma"], 2000)
                self.assertEqual(state["usb_charger_type"], "DCP")

                (supply / "status").write_text("Discharging\n")
                (supply / "current_now").write_text("-2000\n")
                self.assertIsNone(dashboard.system_snapshot()["battery"]["autonomy_minutes"])
                (supply / "time_to_empty_now").write_text("7200\n")
                self.assertEqual(dashboard.system_snapshot()["battery"]["autonomy_minutes"], 120)
                alarm.write_text("hot\n")
                self.assertTrue(dashboard.system_snapshot()["thermal_alarm"])

    def test_charge_limit_command_and_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "power.conf"
            config.write_text("CHARGE_TO=80\n")
            with patch.object(dashboard, "POWER_CONFIG", config), patch.object(dashboard.subprocess, "run") as run:
                run.return_value.returncode = 0
                run.return_value.stderr = ""
                run.return_value.stdout = ""
                result = dashboard.set_charge_limit(80)
        self.assertTrue(result["ok"])
        self.assertEqual(result["charge_limit"], {"limit_percent": 80, "resume_percent": 75})
        self.assertEqual(run.call_args.args[0], [dashboard.MU300_POWER, "charge-limit", "80"])
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(dashboard, "POWER_CONFIG", Path(tmp) / "missing.conf"):
                self.assertEqual(dashboard.charge_limit_snapshot(), {"limit_percent": 100, "resume_percent": None})

    def test_usb_pd_roles_and_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            typec = Path(tmp) / "typec"
            port = typec / "port0"
            port.mkdir(parents=True)
            (port / "data_role").write_text("[device] host\n")
            (port / "power_role").write_text("[sink] source\n")
            (port / "usb_power_delivery_revision").write_text("0x0300\n")
            supply = port / "device" / "power_supply" / "tcpm-source-psy-test"
            supply.mkdir(parents=True)
            for name, value in {"online": "1", "voltage_now": "5000000", "current_max": "2000000", "usb_type": "C PD [PD_PPS]"}.items():
                (supply / name).write_text(value + "\n")
            config = Path(tmp) / "usb-pd"
            config.write_text("on\n")
            with patch.object(dashboard, "TYPEC_DIR", typec), patch.object(dashboard, "USB_PD_CONFIG", config), patch.object(dashboard, "typec_driver_name", return_value="ump9620-tcpc") as driver_name, patch.object(dashboard, "pd_source_offers", return_value=["5 V · 2.4 A", "9 V · 2 A", "12 V · 1.5 A", "PPS 5–11 V · 2 A"]):
                state = dashboard.usb_pd_snapshot()
                driver_name.return_value = "sc27xx-typec"
                self.assertFalse(dashboard.usb_pd_snapshot()["enabled"])
        self.assertEqual(state, {
            "configured": True, "enabled": True, "data_role": "device",
            "power_role": "sink", "revision": "3.0",
            "contract": {"voltage_v": 5.0, "current_a": 2.0, "usb_type": "PD_PPS"},
            "offers": ["5 V · 2.4 A", "9 V · 2 A", "12 V · 1.5 A", "PPS 5–11 V · 2 A"],
        })

    def test_usb_pd_offer_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "current"
            sample.write_text("2400mA\n")
            self.assertEqual(dashboard.sysfs_int_with_unit(sample), 2400)
        values = {
            "1:fixed_supply": {"voltage": 5000, "maximum_current": 2400},
            "2:fixed_supply": {"voltage": 9000, "maximum_current": 2000},
            "3:fixed_supply": {"voltage": 12000, "maximum_current": 1500},
            "4:programmable_supply": {"minimum_voltage": 5000, "maximum_voltage": 11000, "maximum_current": 2000},
        }
        capabilities = []
        for name, readings in values.items():
            capability = MagicMock()
            capability.name = name
            capability.is_dir.return_value = True
            capability.__truediv__.side_effect = lambda key, capability=capability: (capability, key)
            capability.__lt__.side_effect = lambda other, name=name: name < other.name
            capability.readings = readings
            capabilities.append(capability)
        with patch.object(Path, "glob", return_value=capabilities), patch.object(
                dashboard, "sysfs_int_with_unit", side_effect=lambda path: path[0].readings.get(path[1])):
            offers = dashboard.pd_source_offers(Path("unused"))
        self.assertEqual(offers, ["5 V · 2.4 A", "9 V · 2 A", "12 V · 1.5 A", "PPS 5–11 V · 2 A"])

    def test_system_without_sensors(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(dashboard, "POWER_SUPPLY_DIR", Path(tmp) / "none"), patch.object(
                    dashboard, "THERMAL_DIR", Path(tmp) / "none-either"):
                state = dashboard.system_snapshot()
        self.assertFalse(state["battery"]["present"])
        self.assertFalse(state["usb_present"])
        self.assertIsNone(state["temperatures"]["hottest"])

    def test_system_page_layout(self):
        html = (MODULE.parent / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-page="system"', html)
        script = (MODULE.parent / "app.js").read_text(encoding="utf-8")
        self.assertIn('"radio", "diagnostics", "system", "networks", "wifi"', script)
        for element_id in ("batteryChip", "batteryChipLabel", "thermalChip", "thermalChipLabel"):
            self.assertIn(f'id="{element_id}"', html)
        styles = (MODULE.parent / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".thermal-chip.alarm", styles)
        self.assertIn(".battery-chip.usb-present", styles)
        self.assertIn("@keyframes thermal-chip-alarm", styles)
        for label in ("Autonomie estimée", "Tension", "Charge disponible", "Températures", "Limite de charge", "Power Delivery"):
            self.assertIn(label, html)

    def test_complete_snapshot(self):
        answers = {
            "AT+COPS?": '+COPS: 0,2,"20801",13\nOK\n',
            "AT+CEREG?": '+CEREG: 2,1,"1A2B","01234567",13\nOK\n',
            "AT+C5GREG?": "+C5GREG: 0,4\nOK\n",
            "AT+CESQ": "+CESQ: 99,99,255,255,23,55,255,255,255\nOK\n",
            "AT+SPENGMD=0,6,0": LTE_SERVING,
            "AT+SPENGMD=0,0,6": LTE_PHY,
            "AT+SPENGMD=0,14,1": NR_SERVING,
            "AT+SPENGMD=0,6,6": LTE_NEIGHBORS,
            "AT+SPQ5GNCELLEX": NR_NEIGHBORS,
            "AT+CCED=0,1": "+CCED: 208,01,792,26228230,0,6400,81,27\nOK\n",
            "AT+CGEQOSRDP=1": "+CGEQOSRDP: 1,8,0,0,0,0,4294000,4294000\nOK\n",
        }
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "lock.json"
            lock.write_text('{"mode":{"label":"auto"},"endc":"1","cells":[],"caps":{"nr":"1,78"},"nr":{"locked":"78"}}')
            with patch.object(dashboard, "LOCK_CACHE", lock), patch.object(
                    dashboard, "command_output", side_effect=lambda args, timeout=3: (
                        "100.65.145.115" if args[0] == "tailscale" else "3: sipa_eth0 inet 10.1.2.3/8 scope global")):
                state = dashboard.RadioCollector(lambda command, timeout=4: answers[command]).snapshot()
        self.assertTrue(state["ok"])
        self.assertEqual(state["network"]["mode"], "auto")
        self.assertTrue(state["network"]["endc"])
        self.assertEqual(state["network"]["nr_bands"], {"supported": [1, 78], "locked": [78]})
        self.assertEqual(state["network"]["address"], "10.1.2.3/8")
        self.assertEqual(state["tailscale"]["ip"], "100.65.145.115")
        self.assertEqual(state["signal"]["rsrp"], -94.2)
        self.assertEqual(len(state["cells"]), 5)
        self.assertEqual(next(c["frequency_mhz"] for c in state["cells"] if c["role"] == "serving" and c["rat"] == "nr"), 3756.0)
        self.assertEqual(next(c["frequency_mhz"] for c in state["cells"] if c["role"] == "serving" and c["rat"] == "lte"), 2645.0)
        self.assertTrue(state["location"]["available"])
        self.assertEqual(state["location"]["timing_advance"], 27)
        self.assertEqual(state["location"]["distance_m"], 2109)
        lte_state = next(c for c in state["cells"] if c["role"] == "serving" and c["rat"] == "lte")
        self.assertEqual((lte_state["timing_advance"], lte_state["distance_km"]), (27, 2.109))
        self.assertEqual((lte_state["enodeb_id"], lte_state["sector_id"]), (74565, 103))
        self.assertEqual((lte_state["sinr"], lte_state["dl_mcs"]), (26.0, 3))
        self.assertEqual(state["bearer"]["qci"], 8)
        self.assertTrue(all(cell["distance_km"] is None for cell in state["cells"] if cell is not lte_state))


class Http(unittest.TestCase):
    def setUp(self):
        self.service = dashboard.RadioService(runner=lambda command, timeout=4: OPERATOR_SCAN)
        self.state = {
            "ok": True, "updated": "2026-12-07T20:00:00+00:00",
            "network": {"operator": "Orange", "connection": "5G NSA", "nr_bands": {"supported": [1, 78], "locked": []}},
            "signal": {}, "cells": [],
            "operators": {"state": "idle", "items": [], "updated": None, "error": None},
        }
        self.service.publish(self.state)
        dashboard.DashboardHandler.service = self.service
        self.server = dashboard.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.DashboardHandler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.service.stop()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, method, path, headers=None, payload=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        body = None if payload is None else json.dumps(payload)
        if payload is not None:
            headers = {**(headers or {}), "Content-Type": "application/json"}
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        data = response.read()
        status = response.status
        connection.close()
        return status, data

    def test_static_json_and_origin_guard(self):
        status, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"U30 AIR", body)
        status, body = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["network"]["operator"], "Orange")
        status, _ = self.request("POST", "/api/scan", {"Origin": "https://hostile.example"})
        self.assertEqual(status, 403)
        status, _ = self.request("GET", "/not-found")
        self.assertEqual(status, 404)

    def test_operator_scan_job(self):
        status, body = self.request("POST", "/api/scan")
        self.assertEqual(status, 202)
        self.assertTrue(json.loads(body)["started"])
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            state, _ = self.service.current()
            if state["operators"]["state"] == "done":
                break
            time.sleep(0.02)
        self.assertEqual(state["operators"]["state"], "done")
        self.assertEqual(len(state["operators"]["items"]), 8)

    def test_wifi_power_and_settings(self):
        with patch.object(dashboard, "api_call", return_value={"ok": 1}) as api:
            status, _ = self.request("POST", "/api/wifi/power", payload={"state": "off"})
            self.assertEqual(status, 200)
            status, _ = self.request("POST", "/api/wifi/settings", payload={"ssid": "Test", "band": "5", "hidden": False})
            self.assertEqual(status, 200)
            self.assertEqual(api.call_args_list[0].args, ("wifi.power", {"state": "off"}))
            self.assertEqual(api.call_args_list[1].args,
                             ("wifi.set", {"ssid": "Test", "band": "5", "hidden": False}))
        with patch.object(dashboard, "api_call") as api:
            status, _ = self.request("POST", "/api/wifi/power", payload={"state": "invalid"})
            self.assertEqual(status, 400)
            status, _ = self.request("POST", "/api/wifi/settings", payload={"unknown": True})
            self.assertEqual(status, 400)
            api.assert_not_called()

    def test_charge_limit_endpoint(self):
        with patch.object(dashboard, "set_charge_limit", return_value={"ok": True, "charge_limit": {"limit_percent": 80, "resume_percent": 75}}) as setting:
            status, body = self.request("POST", "/api/system/charge-limit", payload={"limit": 80})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["charge_limit"]["limit_percent"], 80)
            setting.assert_called_once_with(80)
        with patch.object(dashboard, "set_charge_limit") as setting:
            for payload in ({"limit": -1}, {"limit": 101}, {"limit": True}, {"limit": "80"}, {"limit": 80, "extra": 1}):
                status, _ = self.request("POST", "/api/system/charge-limit", payload=payload)
                self.assertEqual(status, 400)
            setting.assert_not_called()

    def test_client_and_band_commands(self):
        with patch.object(dashboard, "api_call", return_value={"ok": 1}) as api:
            status, _ = self.request("POST", "/api/wifi/client",
                                     payload={"action": "join", "ssid": "Test", "password": "12345678"})
            self.assertEqual(status, 200)
            status, _ = self.request("POST", "/api/wifi/client", payload={"action": "leave"})
            self.assertEqual(status, 200)
            status, _ = self.request("POST", "/api/radio/bands", payload={"bands": [78]})
            self.assertEqual(status, 200)
            status, _ = self.request("POST", "/api/radio/bands", payload={"bands": []})
            self.assertEqual(status, 200)
            self.assertEqual(api.call_args_list[0].args,
                             ("wificlient.join", {"ssid": "Test", "password": "12345678"}))
            self.assertEqual(api.call_args_list[1].args, ("wificlient.leave", {}))
            self.assertEqual(api.call_args_list[2].args, ("lock.set", {"kind": "nr", "val": "78"}))
            self.assertEqual(api.call_args_list[3].args, ("lock.set", {"kind": "nr", "val": ""}))
        with patch.object(dashboard, "api_call") as api:
            status, _ = self.request("POST", "/api/radio/bands", payload={"bands": [79]})
            self.assertEqual(status, 400)
            status, _ = self.request("POST", "/api/wifi/client", payload={"action": "join", "ssid": "Test"})
            self.assertEqual(status, 400)
            api.assert_not_called()

    def test_radio_refresh_preserves_operator_scan(self):
        state = dict(self.state)
        state["operators"] = {"state": "scanning", "items": [], "updated": None, "error": None}
        self.service.publish(state)
        with patch.object(self.service, "collector") as collector:
            collector.snapshot.return_value = {"ok": True, "network": {"operator": "Orange"}}
            self.service.collect_once()
        current, _ = self.service.current()
        self.assertEqual(current["operators"]["state"], "scanning")
        self.assertEqual(current["network"]["operator"], "Orange")

    def test_fast_system_refresh_preserves_radio_state(self):
        system = {
            "battery": {"present": True, "capacity": 73, "status": "Not charging"},
            "usb_present": True,
            "usb_input_limit_ma": 2000,
        }
        with patch.object(dashboard, "system_snapshot", return_value=system):
            self.service.collect_system_once()
        current, version = self.service.current()
        self.assertEqual(current["network"]["operator"], "Orange")
        self.assertEqual(current["system"], system)
        self.assertGreater(version, 0)

    def test_server_sent_events(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        connection.request("GET", "/events")
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        self.assertTrue(response.headers["Content-Type"].startswith("text/event-stream"))
        lines = []
        for _ in range(4):
            lines.append(response.fp.readline().decode().strip())
        connection.close()
        self.assertEqual(lines[0], "retry: 3000")
        self.assertEqual(lines[2], "event: radio")
        payload = json.loads(lines[3].removeprefix("data: "))
        self.assertEqual(payload["network"]["operator"], "Orange")


if __name__ == "__main__":
    unittest.main()
