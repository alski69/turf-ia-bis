"""Note de chaque partant, sur des points fixés d'après les règles demandées. Aucune cote n'est lue."""
from __future__ import annotations
import zlib
from datetime import date, timedelta
import numpy as np
from . import base3ans, lignes, music, regles, shoes
from .regles import shrunk, history, hippo_key

# points maximum par critère ; les « bonus » ne comptent que s'ils sont obtenus
GALOP = {"lignes": 25, "forme": 15, "distance": 10, "terrain": 9, "parcours": 7, "association": 29}
TROT = {"lignes": 25, "forme": 15, "distance": 10, "chrono": 10, "parcours": 7, "association": 29}
# les cinq statistiques dont la moyenne fait la note « association »
CINQ = ("jockey_cheval", "duo", "entraineur", "jockey", "ici_jockey")
BONUS = {"parcours_jockey": 6, "deferrage": 6, "deferrage_stats": 4, "tout_reuni": 6, "distance_parcours": 4}
MALUS_REFERRE = 6
BON = 0.55          # une statistique est « bonne » à partir d'environ 33 % de placés
NOMS = {"lignes": "lignes (battus / battants)", "forme": "forme du cheval", "distance": "aptitude à la distance", "terrain": "aptitude au terrain",
        "parcours": "réussite sur cet hippodrome", "chrono": "chrono", "jockey": "forme du jockey", "entraineur": "forme de l'entraîneur",
        "duo": "duo jockey/entraîneur", "jockey_cheval": "réussite du couple jockey/cheval",
        "parcours_jockey": "a déjà bien couru ici avec ce jockey", "deferrage": "nouveau déferrage",
        "association": "statistiques jockey / entraîneur / cheval", "deferrage_stats": "déferrage avec de bonnes statistiques",
        "tout_reuni": "toutes les conditions réunies", "distance_parcours": "réussit la distance et le parcours",
        "ici_jockey": "cheval et jockey sur cet hippodrome", "referre": "n'est plus déferré"}
LETTRES = {"PLAT": {"p"}, "ATTELE": {"a"}, "MONTE": {"m"}, "OBSTACLE": {"h", "s", "c"}}
TYPE_OBSTACLE = {"HAIES": {"h"}, "STEEPLE": {"s"}, "CROSS": {"c"}}
TOL = 150          # « même distance » : à 150 m près
T = 8.0            # étalement des probabilités


def _borne(x):
    return max(0.0, min(1.0, float(x)))


def _place(h):
    if h["code"] != "OK" or not h["place"]:
        return 0.0 if h["code"] != "OK" else 0.2
    fs = max(h.get("field_size") or 0, h["place"], 2)
    return 1.0 - (h["place"] - 1) / (fs - 1)


def _apt(courses):
    sel = courses[:12]
    return shrunk(sum(map(_place, sel)), len(sel), 0.5, 2) if sel else None


def _taux(conn, where, args, force=8):
    q = conn.execute(f"""SELECT COUNT(*) n, COALESCE(SUM(finish_pos<=3),0) p FROM runners JOIN races USING(race_id)
        WHERE {where} AND finish_pos IS NOT NULL AND runners.status='PARTANT'""", args).fetchone()
    return _borne(shrunk(q["p"], q["n"], 0.27, force) / 0.6) if q["n"] else None


def partants(conn, race_id):
    race = regles.rows(conn, "SELECT * FROM races WHERE race_id=?", (race_id,))[0]
    rs = regles.rows(conn, "SELECT * FROM runners WHERE race_id=? AND status='PARTANT' ORDER BY num", (race_id,))
    for r in rs:
        r["odds"] = r["odds_ref"] = None          # la bis ne reçoit jamais les cotes
    return race, rs


def analyser(conn, race_id, type_obstacle=None, base=None):
    race, rs = partants(conn, race_id)
    if len(rs) < 3:
        return None
    disc, D, jour = race["discipline"], race.get("distance") or 0, race["date"]
    trot = disc in ("ATTELE", "MONTE")
    ici = hippo_key(race.get("hippodrome"))
    d90 = (date.fromisoformat(jour) - timedelta(days=90)).isoformat()
    d365 = (date.fromisoformat(jour) - timedelta(days=365)).isoformat()
    hist = history(conn, [r["horse_key"] for r in rs], jour)
    ref = regles.filtre(conn, race)
    ln = lignes.compute_lines(conn, race, rs)
    surf = regles.surface(race.get("going"), race.get("track_type"))
    ratings = np.array([ln["ratings"][r["num"]]["rating"] for r in rs])
    ecart = ratings.std() or 1.0
    bareme = TROT if trot else GALOP
    valeurs, chrono = {}, {}
    for r in rs:
        n, j, t, k = r["num"], r.get("jockey"), r.get("trainer"), r["horse_key"]
        h = [x for x in hist.get(k, []) if x.get("discipline") == disc]
        refs = [x for x in h if ref(x)]
        meme_dist = [x for x in refs if D and x["distance"] and abs(x["distance"] - D) <= TOL]
        v = {}
        # lignes : confrontations directes, lignes indirectes et note de réseau
        haut = sum(c["a"] == n for c in ln.get("chains", []))
        bas = sum(c["x"] == n for c in ln.get("chains", []))
        if ln["ratings"][n]["evidence"] > 0 or haut or bas:
            z = (ln["ratings"][n]["rating"] - ratings.mean()) / ecart
            v["lignes"] = _borne(0.5 + 0.3 * ln["h2h"][n] + 0.2 * ((haut - bas) / (haut + bas) if haut + bas else 0) + 0.12 * z)
        lettres = TYPE_OBSTACLE.get(type_obstacle) if disc == "OBSTACLE" and type_obstacle else LETTRES[disc]
        items = music.parse(r.get("music"))
        f = music.form(items, discs=lettres)
        if f is None and disc == "OBSTACLE":
            f = music.form(items, discs=LETTRES[disc])
        v["forme"] = None if f is None else _borne((f + 0.3) / 1.3)
        v["distance"] = _apt(meme_dist)
        v["parcours"] = _apt([x for x in h if hippo_key(x["hippodrome"]) == ici and (not D or not x["distance"] or abs(x["distance"] - D) <= 2 * TOL)])
        if trot:
            temps = [x["rk"] + 0.12 * (D - (x["distance"] or D)) / 100 for x in refs[:12] if x.get("rk") and x["code"] == "OK"]
            chrono[n] = min(temps) if temps else None
        else:
            v["terrain"] = _apt([x for x in h if surf and regles.surface_course(conn, x) == surf
                                 and (race.get("going_score") is None or surf != "HERBE" or _meme_etat(x, race))])
        v["jockey"] = _taux(conn, "jockey=? AND discipline=? AND date<? AND date>=?", (j, disc, jour, d90), 15) if j else None
        v["entraineur"] = _taux(conn, "trainer=? AND discipline=? AND date<? AND date>=?", (t, disc, jour, d90), 15) if t else None
        v["duo"] = _taux(conn, "jockey=? AND trainer=? AND date<? AND date>=?", (j, t, jour, d365), 8) if j and t else None
        v["jockey_cheval"] = _taux(conn, "horse_key=? AND jockey=? AND date<?", (k, j, jour), 3) if j else None
        # notre base de 3 ans remplace les courts historiques quand elle est là (incidents = non placés)
        ensemble = base3ans.jockey_cheval(base, k, j, jour)
        d3 = base3ans.duo(base, disc, j, t, jour)
        if ensemble is not None:
            v["jockey_cheval"] = _borne(shrunk(sum(1 for x in ensemble if not x[3] and 0 < x[1] <= 3), len(ensemble), 0.27, 3) / 0.6) if ensemble else None
        if d3 is not None:
            v["duo"] = _borne(shrunk(d3[2], d3[0], 0.27, 8) / 0.6) if d3[0] else None
        for cle, qui, nom in (("jockey", "jk", j), ("entraineur", "tk", t)):
            s = base3ans.seul(base, disc, qui, nom, jour)
            if s is not None:
                v[cle] = _borne(shrunk(s[2], s[0], 0.27, 15) / 0.6) if s[0] else None
        sur_place = [x for x in ensemble or [] if regles.hippo_key(x[4]) == ici and not x[3]]
        if ensemble is None and j:
            sur_place = [[None, q["finish_pos"]] for q in conn.execute("""SELECT finish_pos FROM runners JOIN races USING(race_id)
                WHERE horse_key=? AND jockey=? AND hippodrome=? AND date<? AND finish_pos IS NOT NULL""", (k, j, race.get("hippodrome"), jour))]
        v["ici_jockey"] = _borne(shrunk(sum(1 for x in sur_place if 0 < x[1] <= 3), len(sur_place), 0.27, 3) / 0.6) if sur_place else None
        connus = [v[c] for c in CINQ if v.get(c) is not None]
        v["association"] = sum(connus) / len(connus) if connus else None
        # bonus : bien couru ici, à cette distance, avec le même jockey
        best = conn.execute("""SELECT MIN(finish_pos) m FROM runners JOIN races USING(race_id) WHERE horse_key=? AND jockey=? AND date<?
            AND discipline=? AND ABS(distance-?)<=? AND finish_pos IS NOT NULL AND hippodrome=?""",
                            (k, j, jour, disc, D, TOL, race.get("hippodrome"))).fetchone()["m"] if j else None
        for x in ensemble or []:
            if regles.hippo_key(x[4]) == ici and not x[3] and x[1] and x[2] and abs(x[2] - D) <= TOL:
                best = min(best or x[1], x[1])
        v["parcours_jockey"] = 1.0 if best and best <= 3 else 0.5 if best and best <= 5 else 0.0
        v["deferrage"] = _deferrage(conn, r, jour) if trot else 0.0
        v["referre"] = _referre(conn, r, jour) if trot else 0.0
        note = v["association"] or 0.0
        v["deferrage_stats"] = v["deferrage"] * note if note >= BON else 0.0
        v["distance_parcours"] = 1.0 if (v.get("distance") or 0) >= 0.65 and (v.get("parcours") or 0) >= 0.65 else 0.0
        bons = sum((v.get(c) or 0) >= BON for c in CINQ if v.get(c) is not None)
        v["tout_reuni"] = 1.0 if len(connus) >= 4 and bons == len(connus) and v["distance_parcours"] and not v["referre"] and (not trot or shoes.d_part(r.get("shoes") or "FERRE") != "FERRE") else 0.0
        valeurs[n] = v
    if trot:
        tri = sorted((t, n) for n, t in chrono.items() if t is not None)
        for i, (_, n) in enumerate(tri):
            valeurs[n]["chrono"] = 1 - i / (len(tri) - 1) if len(tri) > 1 else 0.5
    total = sum(bareme.values())
    points, qualite, details = [], {}, {}
    for r in rs:
        v = valeurs[r["num"]]
        det = {c: round(m * (0.5 if v.get(c) is None else v[c]), 2) for c, m in bareme.items()}      # inconnu = neutre
        det.update({c: round(m * v.get(c, 0.0), 2) for c, m in BONUS.items() if v.get(c)})
        if v.get("referre"):
            det["referre"] = -MALUS_REFERRE
        details[r["num"]] = det
        points.append(sum(det.values()))
        qualite[r["num"]] = sum(m for c, m in bareme.items() if v.get(c) is not None) / total
    # écartés du pronostic : déferrés ou plaqués revenus ferrés (les lignes ont été calculées avec tout le monde)
    ecartes = [r for r in rs if valeurs[r["num"]].get("referre")]
    if ecartes and len(rs) - len(ecartes) >= 3:
        K = {r["num"] for r in rs if not valeurs[r["num"]].get("referre")}
        points = [p for r, p in zip(rs, points) if r["num"] in K]
        rs = [r for r in rs if r["num"] in K]
        ln = {**ln, "pairs": [x for x in ln.get("pairs", []) if x["a"] in K and x["b"] in K],
              "meetings": [x for x in ln.get("meetings", []) if x["a"] in K and x["b"] in K],
              "chains": [x for x in ln.get("chains", []) if x["a"] in K and x["x"] in K],
              "ratings": {n: v for n, v in ln["ratings"].items() if n in K}, "h2h": {n: v for n, v in ln["h2h"].items() if n in K}}
    else:
        ecartes = []
    points = np.array(points)
    p = np.exp((points - points.max()) / T); p /= p.sum()
    g = np.random.default_rng(zlib.crc32(race_id.encode())).gumbel(size=(6000, len(p)))
    t3 = np.bincount(np.argsort(-(np.log(p + 1e-12) + g), axis=1)[:, :3].ravel(), minlength=len(p)) / 6000
    ordre = np.argsort(-points)
    rang = {rs[i]["num"]: k + 1 for k, i in enumerate(ordre)}
    out = []
    for i, r in enumerate(rs):
        n, v = r["num"], valeurs[r["num"]]
        pros = [NOMS[c] for c, m in sorted({**bareme, **BONUS}.items(), key=lambda x: -x[1]) if (v.get(c) or 0) >= 0.65]
        cons = ([NOMS["referre"]] if v.get("referre") else []) + [NOMS[c] for c, m in sorted(bareme.items(), key=lambda x: -x[1]) if v.get(c) is not None and v[c] <= 0.3]
        role = "BASE" if rang[n] <= 2 else "OUTSIDER" if rang[n] <= 5 and p[i] >= 0.8 / len(rs) else None
        out.append({"num": n, "name": r["name"], "jockey": r.get("jockey"), "odds": None, "p_win": float(p[i]), "p_pub": float(p[i]),
                    "p_top3": float(t3[i]), "confidence": float(min(95, 100 * t3[i] * (0.55 + 0.45 * min(1, qualite[n] / 0.8)))),
                    "rank": rang[n], "role": role, "points": round(float(points[i]), 1), "detail": details[n],
                    "pros": pros[:3], "cons": cons[:2]})
    out.sort(key=lambda d: d["rank"])
    return {"race": race, "rows": rs, "runners": out, "lines": ln, "valeurs": valeurs,
            "ecartes": [{"num": r["num"], "name": r["name"]} for r in ecartes]}


def _meme_etat(x, race):
    s = _note_terrain(x.get("going"))
    return s is not None and abs(s - race["going_score"]) <= 0.2


def _note_terrain(going):
    g = str(going or "").lower().replace("è", "e").replace("é", "e").replace("-", " ")
    for mot, note in (("tres lourd", 1.0), ("lourd", .9), ("collant", .8), ("tres souple", .7), ("bon souple", .35), ("souple", .55), ("bon", .2), ("leger", .05)):
        if mot in g:
            return note
    return None


def _referre(conn, r, jour):
    """1 si le cheval était déferré ou plaqué (n'importe quels pieds) à sa dernière course connue et court ferré aujourd'hui."""
    last = conn.execute("""SELECT shoes FROM runners JOIN races USING(race_id) WHERE horse_key=? AND date<?
        AND runners.status='PARTANT' AND shoes IS NOT NULL AND (COALESCE(races.source,'')<>'ZETURF' OR shoes_raw IS NOT NULL)
        ORDER BY date DESC LIMIT 1""", (r["horse_key"], jour)).fetchone()
    return 1.0 if last and r.get("shoes") == "FERRE" and last["shoes"] != "FERRE" else 0.0


def _deferrage(conn, r, jour):
    """1 si le cheval était ferré à sa dernière course connue et court déferré ; 0,5 s'il passe seulement au plaqué."""
    last = conn.execute("""SELECT shoes, shoes_raw FROM runners JOIN races USING(race_id) WHERE horse_key=? AND date<?
        AND runners.status='PARTANT' AND shoes IS NOT NULL AND (COALESCE(races.source,'')<>'ZETURF' OR shoes_raw IS NOT NULL)
        ORDER BY date DESC LIMIT 1""", (r["horse_key"], jour)).fetchone()
    sh = r.get("shoes")
    if not last or not sh:
        return 0.0
    if shoes.d_part(last["shoes"]) == "FERRE" and shoes.d_part(sh) != "FERRE":
        return 1.0
    return 0.5 if last["shoes_raw"] is not None and last["shoes"] == "FERRE" and sh != "FERRE" else 0.0
