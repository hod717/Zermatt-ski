#!/usr/bin/env python3
"""Met à jour conditions.json : bulletin d'avalanche SLF (fr, de, en) + météo MET Norway.

Sans dépendance (bibliothèque standard uniquement). Si une source est
injoignable, les anciennes valeurs de cette source sont conservées.
Le script se termine en erreur seulement si les deux sources échouent.
Les données sont stockées avec des codes neutres : la page les traduit.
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

LANGS = ["fr", "de", "en"]  # le français est la référence de structure
REGIONS = ["Zermatt", "Monte Rosa"]  # le premier sert pour le grand chiffre du bandeau
POINTS = [  # nom, altitude, latitude, longitude
    ("Village", 1620, 46.0207, 7.7491),
    ("Klein Matterhorn", 3883, 45.9392, 7.7306),
]

LEVELS = {"low": 1, "moderate": 2, "considerable": 3, "high": 4, "very_high": 5}
SYMBOLS = ["clearsky", "fair", "partlycloudy", "cloudy", "fog", "heavysnow", "lightsnow",
           "snow", "sleet", "heavyrain", "lightrain", "rain"]
COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]  # codes neutres


def slf_urls(lang):
    return [
        f"https://aws.slf.ch/api/bulletin/caaml/{lang}/json",
        f"https://aws.slf.ch/api/bulletin/caaml?lang={lang}",
    ]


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


def to_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def elevation_obj(e):
    if not e:
        return None
    lo, up = to_int(e.get("lowerBound")), to_int(e.get("upperBound"))
    out = {}
    if lo:
        out["lower"] = lo
    if up:
        out["upper"] = up
    return out or None


def has_region(bulletin, target):
    return any(target.lower() in r.get("name", "").lower() for r in bulletin.get("regions", []))


def match_bulletin(bulletins, ref, target):
    """Retrouve dans une autre langue le bulletin correspondant à `ref`."""
    ids = {r.get("regionID") for r in ref.get("regions", []) if r.get("regionID")}
    for b in bulletins:
        if ids & {r.get("regionID") for r in b.get("regions", [])}:
            return b
    for b in bulletins:
        if has_region(b, target):
            return b
    return None


def region_block(bulletin, target, others):
    if not has_region(bulletin, target):
        return None
    ratings = bulletin.get("dangerRatings", [])
    best = max(ratings, key=lambda r: LEVELS.get(r.get("mainValue"), 0), default=None)
    if not best or best.get("mainValue") not in LEVELS:
        return None
    sub = {"minus": "-", "plus": "+"}.get((find_key(best, "subdivision") or "").lower(), "")
    block = {"name": target, "level": LEVELS[best["mainValue"]], "sub": sub, "problems": []}
    vt = bulletin.get("validTime", {})
    if vt.get("startTime"):
        block["validFrom"] = local_iso(vt["startTime"])
    trend = ((bulletin.get("tendency") or [{}])[0]).get("tendencyType")
    if trend:
        block["trend"] = trend  # code : increasing / steady / decreasing
    seen = {}
    for p in bulletin.get("avalancheProblems", []):
        ptype = p.get("problemType", "")
        nth = seen.get(ptype, 0)
        seen[ptype] = nth + 1
        item = {"type": ptype, "aspects": list(p.get("aspects", []))}
        el = elevation_obj(p.get("elevation"))
        if el:
            item["elevation"] = el
        comment = {}
        fr_text = strip_html(p.get("comment"))
        if fr_text:
            comment["fr"] = fr_text
        for lang, ob in others.items():
            same = [q for q in (ob or {}).get("avalancheProblems", []) if q.get("problemType") == ptype]
            if nth < len(same):
                txt = strip_html(same[nth].get("comment"))
                if txt:
                    comment[lang] = txt
        if comment:
            item["comment"] = comment
        block["problems"].append(item)
    return block


def load_bulletins(lang):
    last = None
    for url in slf_urls(lang):
        try:
            doc = get_json(url, {"User-Agent": UA, "Accept": "application/json"})
            bulletins = doc.get("bulletins") or doc.get("features") and [f["properties"] for f in doc["features"]] or []
            if not bulletins:
                raise ValueError("aucun bulletin dans la réponse")
            print(f"SLF {lang} ok ({url})")
            return bulletins
        except Exception as e:  # on essaie l'adresse suivante
            last = e
            print(f"SLF {url} : {e}", file=sys.stderr)
    raise last


def fetch_avalanche():
    fr = load_bulletins("fr")
    extra = {}
    for lang in LANGS[1:]:
        try:
            extra[lang] = load_bulletins(lang)
        except Exception as e:
            print(f"SLF {lang} : indisponible, le français sera utilisé ({e})", file=sys.stderr)
    regions, first = [], None
    for target in REGIONS:
        for b in fr:
            if not has_region(b, target):
                continue
            others = {lang: match_bulletin(bl, b, target) for lang, bl in extra.items()}
            blk = region_block(b, target, others)
            if blk:
                regions.append(blk)
                first = first or b
                break
    if not regions:
        raise ValueError("régions Zermatt / Monte Rosa introuvables")
    out = {"regions": regions}
    vt = first.get("validTime", {})
    if vt.get("endTime"):
        out["validTo"] = local_iso(vt["endTime"])
    if first.get("nextUpdate"):
        out["nextBulletin"] = local_iso(first["nextUpdate"])
    return out


def symbol_code(code):
    code = (code or "").split("_")[0]
    for s in SYMBOLS:
        if code.startswith(s):
            return s
    return None


def fetch_point(name, alt, lat, lon):
    url = f"https://api.met.no/weatherapi/locationforecast/2.0/compact?lat={lat:.4f}&lon={lon:.4f}&altitude={alt}"
    series = get_json(url)["properties"]["timeseries"]
    now = series[0]["data"]
    det = now["instant"]["details"]
    nxt = now.get("next_1_hours") or now.get("next_6_hours") or {}
    w = {"place": name, "alt": alt, "temp": round(det["air_temperature"])}
    code = symbol_code(nxt.get("summary", {}).get("symbol_code"))
    if code:
        w["code"] = code
    if "wind_speed" in det:
        w["windKmh"] = round(det["wind_speed"] * 3.6)
        w["windDir"] = COMPASS[round(det.get("wind_from_direction", 0) / 45) % 8]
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
    print("MET Norway ok")
    return {
        "weather": weather,
        "precip": {
            "today": round(days.get(today, 0), 1),
            "tomorrow": round(days.get(today + dt.timedelta(days=1), 0), 1),
        },
    }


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
