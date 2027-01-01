#!/usr/bin/env python3
"""Met à jour conditions.json : bulletin d'avalanche SLF (fr, de, en), météo MET Norway
et mesures de vent MeteoSwiss (stations de Zermatt et du Gornergrat).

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

WIND_BASE = os.environ.get("WIND_BASE", "https://data.geo.admin.ch").rstrip("/")
WIND_COLL = "ch.meteoschweiz.ogd-smn"
WIND_STATIONS = [("ZER", "Zermatt"), ("GOR", "Gornergrat")]  # abréviation MeteoSwiss, nom affiché
WIND_IDS = {"speed": "fkl010z0", "gust": "fkl010z1", "dir": "dkl010z0", "temp": "tre200s0"}
HOLFUY_STATIONS = [(1639, "Rothorn"), (1287, "Klein Matterhorn")]  # balises du Zermatt Flight Club
WIND_KEEP = 24  # dernières mesures de 10 min conservées (4 h)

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
    fc = []  # prévision de modèle : vent des 12 prochaines heures
    for ts in series[:12]:
        d = ts["data"]["instant"]["details"]
        if "wind_speed" in d:
            fc.append({"t": local_iso(ts["time"]), "kmh": round(d["wind_speed"] * 3.6),
                       "dir": round(d.get("wind_from_direction", 0)) % 360})
    if fc:
        w["fc"] = fc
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


def get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def csv_rows(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    head = [h.strip().strip('"').lstrip("\ufeff") for h in lines[0].split(";")]
    return [dict(zip(head, [c.strip().strip('"') for c in ln.split(";")])) for ln in lines[1:]]


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_ts(s):
    """Horodatage MeteoSwiss (UTC) -> datetime aware."""
    s = (s or "").strip()
    for fmt in ("%d.%m.%Y %H:%M", "%Y%m%d%H%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"):
        try:
            return dt.datetime.strptime(s, fmt).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            pass
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def wind_unit():
    """Unité de la vitesse du vent, lue dans le fichier officiel des paramètres (m/s par défaut)."""
    try:
        rows = csv_rows(get_text(f"{WIND_BASE}/{WIND_COLL}/ogd-smn_meta_parameters.csv"))
        for r in rows:
            if WIND_IDS["speed"] in r.values():
                txt = " ".join(r.values()).lower()
                if "km/h" in txt:
                    return "km/h"
                if "m/s" in txt:
                    return "m/s"
    except Exception as e:
        print(f"MeteoSwiss paramètres : {e}", file=sys.stderr)
    return "m/s"


def station_meta():
    out = {}
    try:
        for r in csv_rows(get_text(f"{WIND_BASE}/{WIND_COLL}/ogd-smn_meta_stations.csv")):
            ab = (r.get("station_abbr") or "").upper()
            alt = next((to_float(v) for k, v in r.items() if "height" in k.lower() and "masl" in k.lower()), None)
            out[ab] = {"alt": round(alt) if alt else None}
    except Exception as e:
        print(f"MeteoSwiss stations : {e}", file=sys.stderr)
    return out


def station_rows(abbr):
    a = abbr.lower()
    urls = [f"{WIND_BASE}/{WIND_COLL}/{a}/ogd-smn_{a}_t_now.csv"]
    try:  # adresse officielle donnée par le catalogue STAC, au cas où le chemin changerait
        item = get_json(f"{WIND_BASE}/api/stac/v1/collections/{WIND_COLL}/items/{a}")
        for key, asset in item.get("assets", {}).items():
            if key.endswith("_t_now.csv") and asset.get("href") not in urls:
                urls.append(asset["href"])
    except Exception as e:
        print(f"MeteoSwiss STAC {abbr} : {e}", file=sys.stderr)
    last = None
    for url in urls:
        try:
            rows = csv_rows(get_text(url))
            if rows:
                return rows
        except Exception as e:
            last = e
            print(f"MeteoSwiss {url} : {e}", file=sys.stderr)
    raise last or ValueError("aucune ligne")


def holfuy_stations(old):
    """Rothorn et Klein Matterhorn (API publique Holfuy) ; l'historique s'accumule d'un passage à l'autre."""
    data = []
    try:
        ids = ",".join(str(i) for i, _ in HOLFUY_STATIONS)
        data = get_json(f"https://api.holfuy.com/?s={ids}&info").get("data", [])
    except Exception as e:
        print(f"Holfuy : {e}", file=sys.stderr)
    out = []
    for sid, label in HOLFUY_STATIONS:
        abbr = f"H{sid}"
        merged = {dt.datetime.fromisoformat(p["t"]): p for p in old.get(abbr, []) if p.get("t")}
        alt = None
        for d in data:
            if d.get("stationId") != sid or not d.get("dateTime"):
                continue
            alt = d.get("altitude")
            t = dt.datetime.fromisoformat(d["dateTime"])
            wind = d.get("wind", {})
            pt = {"t": t.astimezone(TZ).isoformat(timespec="seconds")}
            for key, val in (("kmh", wind.get("speed")), ("gust", wind.get("gust")),
                             ("dir", wind.get("direction")), ("temp", d.get("temperature"))):
                if val is not None:
                    pt[key] = val if key == "temp" else round(val)
            merged[t] = pt
        series = [merged[k] for k in sorted(merged)][-WIND_KEEP:]
        if series:
            st = {"abbr": abbr, "name": label, "series": series}
            st["alt"] = alt or {1639: 3040, 1287: 3800}[sid]
            out.append(st)
    return out


def fetch_wind():
    unit = wind_unit()
    k = 3.6 if unit == "m/s" else 1.0
    meta = station_meta()
    stations = []
    old = {}
    try:
        for st0 in json.loads(DATA.read_text(encoding="utf-8")).get("wind", {}).get("stations", []):
            old[st0.get("abbr")] = st0.get("series", [])
    except Exception:
        pass
    for abbr, label in WIND_STATIONS:
        try:
            rows = station_rows(abbr)
        except Exception as e:
            print(f"MeteoSwiss {abbr} : {e}", file=sys.stderr)
            continue
        series = []
        for r in rows:
            t = parse_ts(r.get("reference_timestamp") or r.get("time") or "")
            sp, gu = to_float(r.get(WIND_IDS["speed"])), to_float(r.get(WIND_IDS["gust"]))
            di, te = to_float(r.get(WIND_IDS["dir"])), to_float(r.get(WIND_IDS["temp"]))
            if t is None or (sp is None and gu is None and di is None and te is None):
                continue
            pt = {"t": t.astimezone(TZ).isoformat(timespec="seconds")}
            if sp is not None:
                pt["kmh"] = round(sp * k)
            if gu is not None:
                pt["gust"] = round(gu * k)
            if di is not None:
                pt["dir"] = round(di) % 360
            if te is not None:
                pt["temp"] = round(te, 1)
            series.append(pt)
        # fusion avec les mesures déjà enregistrées (le fichier « now » ne couvre que le jour UTC en cours)
        merged = {dt.datetime.fromisoformat(p["t"]): p for p in old.get(abbr, []) if p.get("t")}
        merged.update({dt.datetime.fromisoformat(p["t"]): p for p in series})
        series = [merged[k] for k in sorted(merged)][-WIND_KEEP:]
        if series:
            st = {"abbr": abbr, "name": label, "series": series}
            if meta.get(abbr, {}).get("alt"):
                st["alt"] = meta[abbr]["alt"]
            stations.append(st)
    stations += holfuy_stations(old)
    if not stations:
        raise ValueError("aucune station de vent lisible")
    print(f"MeteoSwiss vent ok ({len(stations)} stations, unité {unit})")
    return {"wind": {"source": "MeteoSwiss", "unit": unit,
                     "fetchedAt": dt.datetime.now(TZ).isoformat(timespec="seconds"),
                     "stations": stations}}


def main():
    data = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}
    ok = False
    for name, fn in (("SLF", fetch_avalanche), ("MET Norway", fetch_weather), ("MeteoSwiss vent", fetch_wind)):
        try:
            data.update(fn())
            ok = True
        except Exception as e:
            print(f"{name} : échec, anciennes valeurs conservées ({e})", file=sys.stderr)
    if not ok:
        return 1
    data.pop("holfuyProbe", None)
    data["updatedAt"] = dt.datetime.now(TZ).isoformat(timespec="seconds")
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
