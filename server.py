#!/usr/bin/env python3
"""Abfahrtstafel – kleiner Server ohne externe Abhängigkeiten (nur Python 3.9+).

Start:        python3 server.py
Demo-Daten:   DEMO=1 python3 server.py      (ohne Internet, zum Layout-Testen)
Browser:      http://localhost:8080
"""
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).parent
CONFIG_FILE = BASE / "config.json"

API = os.environ.get("MOTIS_API", "https://api.transitous.org")
PORT = int(os.environ.get("PORT", "8080"))
# Transitous ist ein Gemeinschaftsdienst mit Nutzungsregeln (leichte Last, eigener
# User-Agent mit Kontakt). Deshalb: höchstens alle REFRESH_SECONDS echte Abfragen.
REFRESH = int(os.environ.get("REFRESH_SECONDS", "120"))
DEMO = os.environ.get("DEMO") == "1"

# Nur Züge: Fernverkehr, Regionalverkehr, S-Bahn
RAIL_MODES = [
    "HIGHSPEED_RAIL", "LONG_DISTANCE", "NIGHT_RAIL",
    "REGIONAL_FAST_RAIL", "REGIONAL_RAIL", "SUBURBAN", "RAIL",
]

DEFAULT_CONFIG = {
    "stopName": "Mainz Hbf",
    "stopId": None,
    "count": 14,
    "contact": "bitte-hier-e-mail-eintragen@example.org",
}

lock = threading.Lock()
cache = {"stopId": None, "ts": 0.0, "data": None}


# ---------- Konfiguration ----------
def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text("utf-8")))
        except (OSError, ValueError):
            pass
    return cfg


def save_config(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), "utf-8")


# ---------- HTTP zur API ----------
def api_get(path, params):
    cfg = load_config()
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"abfahrtstafel/0.1 (privates Hobbyprojekt; {cfg['contact']})",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_stations(text):
    res = api_get("/api/v1/geocode", {"text": text, "type": "STOP"})
    out = []
    for m in res:
        if m.get("type", "STOP") != "STOP":
            continue
        out.append({"id": m["id"], "name": m.get("name", m["id"]),
                    "area": ", ".join(a.get("name", "") for a in m.get("areas", [])
                                       if a.get("default") or a.get("adminLevel") in (7, 8))})
    return out


def resolve_stop(cfg):
    if cfg.get("stopId"):
        return cfg["stopId"]
    matches = search_stations(cfg["stopName"])
    if not matches:
        raise RuntimeError(f"Kein Halt gefunden für „{cfg['stopName']}“")
    cfg["stopId"] = matches[0]["id"]
    cfg["stopName"] = matches[0]["name"]
    save_config(cfg)
    return cfg["stopId"]


# ---------- Abfahrten ----------
def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def normalize(stop_time):
    place = stop_time.get("place", {}) or {}
    dep_s = place.get("departure") or stop_time.get("departure")
    sched_s = place.get("scheduledDeparture") or stop_time.get("scheduledDeparture") or dep_s
    dep, sched = parse_time(dep_s), parse_time(sched_s)
    if not dep:
        return None
    delay = round((dep - sched).total_seconds() / 60) if sched else 0
    dest = (stop_time.get("tripTo") or {}).get("name") or stop_time.get("headsign") or ""
    track = place.get("track") or stop_time.get("track")
    sched_track = place.get("scheduledTrack") or stop_time.get("scheduledTrack")
    cancelled = bool(stop_time.get("cancelled") or stop_time.get("tripCancelled")
                     or place.get("cancelled"))
    return {
        "line": stop_time.get("routeShortName") or stop_time.get("displayName") or "",
        "mode": stop_time.get("mode", ""),
        "destination": dest,
        "scheduled": sched.isoformat() if sched else dep.isoformat(),
        "actual": dep.isoformat(),
        "delay": delay,
        "realtime": bool(stop_time.get("realTime")),
        "track": track or "",
        "trackChanged": bool(track and sched_track and track != sched_track),
        "cancelled": cancelled,
        "operator": stop_time.get("agencyName", ""),
    }


def fetch_departures(cfg):
    stop_id = resolve_stop(cfg)
    params = {"stopId": stop_id, "n": 40, "mode": ",".join(RAIL_MODES)}
    try:
        res = api_get("/api/v6/stoptimes", params)
    except urllib.error.HTTPError as e:
        if e.code != 400:
            raise
        params.pop("mode")  # Falls der Modus-Filter abgelehnt wird: ungefiltert holen
        res = api_get("/api/v6/stoptimes", params)
    rows = [normalize(st) for st in res.get("stopTimes", [])]
    rows = [r for r in rows if r and (not r["mode"] or r["mode"] in RAIL_MODES)]
    rows.sort(key=lambda r: r["actual"])
    return rows


def demo_departures():
    from datetime import timedelta
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    spec = [
        ("RE 2", "REGIONAL_RAIL", "Frankfurt(Main)Hbf", 3, 0, "2"),
        ("S 8", "SUBURBAN", "Wiesbaden Hbf", 6, 2, "3"),
        ("ICE 27", "HIGHSPEED_RAIL", "Berlin Ostbahnhof", 9, 0, "4"),
        ("RB 33", "REGIONAL_RAIL", "Bingen(Rhein)Hbf", 13, 7, "5"),
        ("RE 14", "REGIONAL_RAIL", "Koblenz Hbf", 17, 0, "6"),
        ("S 6", "SUBURBAN", "Frankfurt Süd", 21, 0, "3"),
        ("IC 2310", "LONG_DISTANCE", "Stuttgart Hbf", 26, 0, "1"),
        ("RB 35", "REGIONAL_RAIL", "Mannheim Hbf", 31, -1, "7"),
    ]
    rows = []
    for line, mode, dest, minutes, delay, track in spec:
        sched = now + timedelta(minutes=minutes)
        rows.append({
            "line": line, "mode": mode, "destination": dest,
            "scheduled": sched.isoformat(),
            "actual": (sched + timedelta(minutes=max(delay, 0))).isoformat(),
            "delay": max(delay, 0), "realtime": True, "track": track,
            "trackChanged": line == "RB 33", "cancelled": delay == -1, "operator": "Demo",
        })
    return rows


def get_departures():
    cfg = load_config()
    now = datetime.now().timestamp()
    with lock:
        fresh = (cache["data"] is not None and cache["stopId"] == cfg.get("stopId")
                 and now - cache["ts"] < REFRESH)
        if fresh and not DEMO:
            return cache["data"]
        try:
            rows = demo_departures() if DEMO else fetch_departures(cfg)
            cache.update(stopId=cfg.get("stopId"), ts=now, data={
                "station": cfg["stopName"] + (" (Demo)" if DEMO else ""),
                "departures": rows[: int(cfg.get("count", 14))],
                "fetchedAt": datetime.now(timezone.utc).isoformat(),
                "error": None,
            })
        except Exception as e:  # noqa: BLE001 – wir wollen die Tafel nie abstürzen lassen
            msg = f"Abfrage fehlgeschlagen: {e}"
            if cache["data"] is not None:
                cache["data"] = {**cache["data"], "error": msg}
                cache["ts"] = now - REFRESH + 20  # in 20 s erneut versuchen
            else:
                return {"station": cfg["stopName"], "departures": [], "fetchedAt": None, "error": msg}
        return cache["data"]


# ---------- HTTP-Server ----------
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        url = urllib.parse.urlparse(self.path)
        if url.path in ("/", "/index.html"):
            self._send(200, (BASE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/api/departures":
            self._send(200, get_departures())
        elif url.path == "/api/stations":
            q = urllib.parse.parse_qs(url.query).get("q", [""])[0].strip()
            if len(q) < 2:
                return self._send(200, [])
            try:
                self._send(200, search_stations(q))
            except Exception as e:  # noqa: BLE001
                self._send(502, {"error": str(e)})
        else:
            self._send(404, {"error": "nicht gefunden"})

    def do_POST(self):  # noqa: N802
        if self.path != "/api/station":
            return self._send(404, {"error": "nicht gefunden"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            cfg = load_config()
            cfg["stopId"], cfg["stopName"] = body["id"], body["name"]
            save_config(cfg)
            with lock:
                cache.update(stopId=None, ts=0.0, data=None)
            self._send(200, {"ok": True})
        except (ValueError, KeyError):
            self._send(400, {"error": "id und name erforderlich"})

    def log_message(self, *args):  # ruhiger Log
        pass


if __name__ == "__main__":
    print(f"Abfahrtstafel läuft auf http://localhost:{PORT}"
          f"{'  [DEMO-Modus]' if DEMO else ''}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
