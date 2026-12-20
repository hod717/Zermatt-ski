#!/usr/bin/env python3
"""Met à jour data/conditions.json : bulletin d'avalanche SLF + météo MET Norway.

Sans dépendance (bibliothèque standard uniquement). Si une source est
injoignable, les anciennes valeurs de cette source sont conservées.
Le script se termine en erreur seulement si les deux sources échouent.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
if BASE.name == "scripts":
    BASE = BASE.parent
DATA = BASE / "data" / "conditions.json"
if not DATA.exists():
    DATA = BASE / "conditions.json"  # fichiers déposés à plat à la racine
TZ = ZoneInfo("Europe/Zurich")
UA = os.environ.get("MET_USER_AGENT", "zermatt-ski-page (contact: a-remplacer@example.com)")

# Adresses essayées dans l'ordre pour le bulletin SLF (français).
SLF_URLS = [
    "https://aws.slf.ch/api/bulletin/caaml/fr/json",
    "https://aws.slf.ch/api/bulletin/caaml?lang=fr",
]
REGIONS = ["Zermatt", "Monte Rosa"]  # le premier sert pour le grand chiffre du bandeau
POINTS = [  # nom, altitude, latitude, longitude
    ("Village", 1620, 46.0207, 7.7491),
    ("Klein Matterhorn", 3883, 45.9392, 7.7306),
]

LEVELS = {"low": 1, "moderate": 2, "considerable": 3, "high": 4, "very_high": 5}
PROBLEMS = {
    "new_snow": "Neige fraîche",
    "wind_slab": "Neige soufflée",
    "persistent_weak_layers": "Couche fragile dans le manteau neigeux",
    "wet_snow": "Neige humide",
    "gliding_snow": "Avalanches de glissement",
    "cornices": "Corniches",
    "no_distinct_avalanche_problem": "Pas de problème d'avalanche marqué",
    "favourable_situation": "Situation favorable",
}
ASPECTS = {"W": "O", "NW": "NO", "SW": "SO"}
TRENDS = {"increasing": "en hausse", "steady": "stable", "decreasing": "en baisse"}
SYMBOLS = [  # préfixe du symbole MET -> texte
    ("clearsky", "dégagé"), ("fair", "peu nuageux"), ("partlycloudy", "nuageux par endroits"),
    ("cloudy", "nuageux"), ("fog", "brouillard"), ("heavysnow", "forte neige"),
    ("lightsnow", "faible neige"), ("snow", "neige"), ("sleet", "neige mouillée"),
    ("heavyrain", "forte pluie"), ("lightrain", "faible pluie"), ("rain", "pluie"),
]
COMPASS = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]


def get_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def local_iso(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(TZ).isoformat(timespec="seconds")


def find_key(obj, key):
    """Cherche récursivement une clé (la subdivision +/- n'a pas toujours le même emplacement)."""
    if isinstance(obj, dict):
        if key in obj and isinstance(obj[key], str):
            return obj[key]
        for v in obj.values():
            r = find_key(v, key)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_key(v, key)
            if r:
                return r
    return None


def strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def elevation_text(e):
    if not e:
        return None
    lo, up = e.get("lowerBound"), e.get("upperBound")
    if lo and not up:
        return f"au-dessus de {lo} m"
    if up and not lo:
        return f"en dessous de {up} m"
    if lo and up:
        return f"entre {lo} et {up} m"
    return None


def region_block(bulletin, target):
    names = [r.get("name", "") for r in bulletin.get("regions", [])]
    if not any(target.lower() in n.lower() for n in names):
        return None
    ratings = bulletin.get("dangerRatings", [])
    best = max(ratings, key=lambda r: LEVELS.get(r.get("mainValue"), 0), default=None)
    if not best or best.get("mainValue") not in LEVELS:
        return None
    sub = {"minus": "-", "plus": "+"}.get((find_key(best, "subdivision") or "").lower(), "")
    block = {
        "name": target,
        "level": LEVELS[best["mainValue"]],
        "sub": sub,
        "problems": [],
    }
    vt = bulletin.get("validTime", {})
    if vt.get("startTime"):
        block["validFrom"] = local_iso(vt["startTime"])
    tend = (bulletin.get("tendency") or [{}])[0]
    trend = TRENDS.get(tend.get("tendencyType", ""))
    if trend:
        block["trend"] = trend
    for p in bulletin.get("avalancheProblems", []):
        item = {
            "type": PROBLEMS.get(p.get("problemType"), p.get("problemType", "Problème d'avalanche")),
            "aspects": [ASPECTS.get(a, a) for a in p.get("aspects", [])],
        }
        el = elevation_text(p.get("elevation"))
        if el:
            item["elevation"] = el
        comment = strip_html(p.get("comment"))
        if comment:
            item["comment"] = comment
        block["problems"].append(item)
    return block


def fetch_avalanche():
    last = None
    for url in SLF_URLS:
        try:
            doc = get_json(url, {"User-Agent": UA, "Accept": "application/json"})
            bulletins = doc.get("bulletins") or doc.get("features") and [f["properties"] for f in doc["features"]] or []
            if not bulletins:
                raise ValueError("aucun bulletin dans la réponse")
            regions = []
            for target in REGIONS:
                for b in bulletins:
                    blk = region_block(b, target)
                    if blk:
                        blk["_bulletin"] = b
                        regions.append(blk)
                        break
            if not regions:
                raise ValueError("régions Zermatt / Monte Rosa introuvables")
            b0 = regions[0].pop("_bulletin")
            for r in regions[1:]:
                r.pop("_bulletin", None)
            out = {"regions": regions}
            vt = b0.get("validTime", {})
            if vt.get("endTime"):
                out["validTo"] = local_iso(vt["endTime"])
            if b0.get("nextUpdate"):
                out["nextBulletin"] = local_iso(b0["nextUpdate"])
            print(f"SLF ok ({url})")
            return out
        except Exception as e:  # on essaie l'adresse suivante
            last = e
            print(f"SLF {url} : {e}", file=sys.stderr)
    raise last


def symbol_text(code):
    code = (code or "").split("_")[0]
    for prefix, text in SYMBOLS:
        if code.startswith(prefix):
            return text
    return None


def fetch_point(name, alt, lat, lon):
    url = f"https://api.met.no/weatherapi/locationforecast/2.0/compact?lat={lat:.4f}&lon={lon:.4f}&altitude={alt}"
    series = get_json(url)["properties"]["timeseries"]
    now = series[0]["data"]
    det = now["instant"]["details"]
    nxt = now.get("next_1_hours") or now.get("next_6_hours") or {}
    w = {"place": name, "alt": alt, "temp": round(det["air_temperature"])}
    text = symbol_text(nxt.get("summary", {}).get("symbol_code"))
    if text:
        w["text"] = text
    if "wind_speed" in det:
        kmh = round(det["wind_speed"] * 3.6)
        d = COMPASS[round(det.get("wind_from_direction", 0) / 45) % 8]
        w["wind"] = f"{kmh} km/h {d}"
    return w, series


def precip_by_day(series):
    days = {}
    for ts in series:
        d = ts["data"]
        t = dt.datetime.fromisoformat(ts["time"].replace("Z", "+00:00")).astimezone(TZ).date()
        blk = d.get("next_1_hours") or d.get("next_6_hours")
        if not blk:
            continue
        days[t] = days.get(t, 0) + blk["details"].get("precipitation_amount", 0)
    return days


def fetch_weather():
    weather, village_series = [], None
    for i, p in enumerate(POINTS):
        w, series = fetch_point(*p)
        weather.append(w)
        if i == 0:
            village_series = series
    days = precip_by_day(village_series)
    today = dt.datetime.now(TZ).date()
    out = {"weather": weather}
    # « aujourd'hui » = ce qu'il reste à tomber depuis l'heure de la prévision
    out["precip"] = {
        "today": round(days.get(today, 0), 1),
        "tomorrow": round(days.get(today + dt.timedelta(days=1), 0), 1),
    }
    print("MET Norway ok")
    return out


def main():
    data = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}
    ok = False
    for name, fn in (("SLF", fetch_avalanche), ("MET Norway", fetch_weather)):
        try:
            data.update(fn())
            ok = True
        except Exception as e:
            print(f"{name} : échec, anciennes valeurs conservées ({e})", file=sys.stderr)
    if not ok:
        return 1
    data["updatedAt"] = dt.datetime.now(TZ).isoformat(timespec="seconds")
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
