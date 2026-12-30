"""Règles de la bis : quelles courses passées servent de référence.

PLAT     course en PSF à Chantilly ou Deauville : PSF de Chantilly et de Deauville seulement ;
         course en PSF / sable ailleurs        : tous les hippodromes, même surface ;
         herbe à Saint-Cloud ou ParisLongchamp : ces deux hippodromes réunis ;
         course sur l'herbe ailleurs en France : même hippodrome ;
         course sur l'herbe à l'étranger       : tous les hippodromes, même surface.
TROT     à Vincennes : Vincennes seulement ; ailleurs : tous les hippodromes.
OBSTACLE à Auteuil   : Auteuil seulement ;   ailleurs : tous les hippodromes.

Surface inconnue : acceptée seulement sur le même hippodrome ; en France, il faut en plus que cette piste n'ait qu'une surface connue."""
from __future__ import annotations
import json, pathlib, re, unicodedata
from collections import defaultdict

_PREFIX = re.compile(r"^(PARIS|CHL|BE|GB|IRE|USA|ARG|URU|HK|BRA|AUS|JPN|UAE)-")
_ALIAS = json.loads(pathlib.Path(__file__).with_name("hippo_alias.json").read_text(encoding="utf-8"))["alias"]
GROUPE_PSF = ("CHANTILLY", "DEAUVILLE")
GROUPE_HERBE = ("SAINTCLOUD", "PARISLONGCHAMP")     # pistes en herbe de Paris, lignes comparées entre elles


def hippo_key(name):
    s = unicodedata.normalize("NFD", name or "").encode("ascii", "ignore").decode().upper().strip()
    s = re.sub(r"\(.*?\)", "", s)                          # « MONS (GHLIN) » = « MONS »
    k = re.sub(r"[^A-Z0-9]", "", _PREFIX.sub("", s))
    return _ALIAS.get(k, k)


def surface(going, track_type=None):
    """'PSF' | 'SABLE' | 'HERBE' | None. Le mot « PSF » l'emporte sur le type « GAZON » parfois collé à côté."""
    g = unicodedata.normalize("NFD", f"{going or ''}").encode("ascii", "ignore").decode().upper().strip()
    t = str(track_type or "").upper()
    if g.startswith("PSF") or g == "STANDARD" or t == "PSF":
        return "PSF"
    if g in ("RAPIDE", "LENT", "BOUEUX", "HUMIDE RAPIDE") or t in ("SABLE", "CENDREE"):
        return "SABLE"
    if t in ("HERBE", "GAZON") or re.match(r"(TRES )?(BON|SOUPLE|LOURD|LEGER|COLLANT)", g):
        return "HERBE"
    return None


def shrunk(k, n, prior, strength):
    return (k + prior * strength) / (n + strength)


def sane_rk(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 55 <= v <= 110 else None


def rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args)]


_cache = {}


def _surfaces(conn):
    """Surface retrouvée par (date, piste, distance) dans les courses collectées, et surfaces connues par piste."""
    if id(conn) not in _cache:
        par_course, par_piste = {}, defaultdict(set)
        for table in ("races", "hist_races"):
            for r in conn.execute(f"SELECT date, hippodrome, distance, going, track_type FROM {table} WHERE discipline='PLAT'"):
                s = surface(r["going"], r["track_type"])
                if s:
                    k = hippo_key(r["hippodrome"])
                    par_course[(r["date"], k, r["distance"])] = s
                    par_piste[k].add(s)
        _cache[id(conn)] = (par_course, par_piste)
    return _cache[id(conn)]


def surface_course(conn, h):
    return surface(h.get("going"), h.get("track_type")) or _surfaces(conn)[0].get((h.get("date"), hippo_key(h.get("hippodrome")), h.get("distance")))


def etrangere(race):
    return race.get("source") == "ZETURF" or (race.get("country") or "FRA").upper() != "FRA"


def filtre(conn, race):
    """-> fonction(course passée) -> True si elle sert de référence pour `race`."""
    disc, ici = race["discipline"], hippo_key(race.get("hippodrome"))
    if disc in ("ATTELE", "MONTE"):
        return (lambda h: hippo_key(h["hippodrome"]) == ici) if ici == "VINCENNES" else (lambda h: True)
    if disc == "OBSTACLE":
        return (lambda h: hippo_key(h["hippodrome"]) == ici) if ici == "AUTEUIL" else (lambda h: True)
    cible = surface(race.get("going"), race.get("track_type"))
    mono = len(_surfaces(conn)[1].get(ici, set()) - ({cible} if cible else set())) == 0

    def ok(h):
        k, s = hippo_key(h["hippodrome"]), surface_course(conn, h)
        if ici in GROUPE_HERBE and cible in ("HERBE", None):
            return k in GROUPE_HERBE and s in ("HERBE", None)      # surface souvent absente de l'historique : ces pistes sont en herbe
        if cible is None:
            return k == ici
        if cible == "PSF" and ici in GROUPE_PSF:
            return k in GROUPE_PSF and s == "PSF"
        if s is None:
            return k == ici and (mono or etrangere(race))   # étranger : la surface n'est presque jamais notée dans l'historique
        if cible == "HERBE" and not etrangere(race):
            return k == ici and s == cible
        return s == cible
    return ok


def texte_regle(race):
    disc, ici = race["discipline"], hippo_key(race.get("hippodrome"))
    if disc in ("ATTELE", "MONTE"):
        return "courses de Vincennes uniquement" if ici == "VINCENNES" else "tous les hippodromes croisés"
    if disc == "OBSTACLE":
        return "courses d'Auteuil uniquement" if ici == "AUTEUIL" else "tous les hippodromes croisés"
    s = surface(race.get("going"), race.get("track_type"))
    if ici in GROUPE_HERBE and s in ("HERBE", None):
        return "herbe : Saint-Cloud et ParisLongchamp réunis"
    if s is None:
        return "surface inconnue : même hippodrome uniquement"
    if s == "PSF" and ici in GROUPE_PSF:
        return "PSF de Chantilly et Deauville"
    if s == "HERBE" and not etrangere(race):
        return "herbe : même hippodrome"
    return f"tous les hippodromes, surface {s} uniquement"


def history(conn, keys, before):
    out = defaultdict(list)
    for i in range(0, len(keys), 400):
        ch = keys[i:i + 400]
        for r in conn.execute(f"""SELECT r.*, h.date, h.hippodrome, h.discipline, h.distance, h.going, h.field_size, h.track_type
                FROM hist_results r JOIN hist_races h USING(hist_id)
                WHERE r.horse_key IN ({','.join('?' * len(ch))}) AND h.date<? ORDER BY h.date DESC""", [*ch, before]):
            d = dict(r); d["rk"] = sane_rk(d.get("rk")); out[r["horse_key"]].append(d)
    return out
