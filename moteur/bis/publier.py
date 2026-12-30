"""Publie les pronostics de la bis dans data/. La base principale est ouverte en lecture seule ; la bis a son propre registre."""
from __future__ import annotations
import os
import datetime as dt, json, pathlib, sqlite3, sys, urllib.request
from zoneinfo import ZoneInfo
from . import affichage, base3ans, cotes, moteur, music, regles, reperes, tournoi, shoes

PARIS = ZoneInfo("Europe/Paris")


def ouvrir_principale(chemin):
    c = sqlite3.connect(f"file:{pathlib.Path(chemin).resolve()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def registre(chemin):
    c = sqlite3.connect(chemin); c.row_factory = sqlite3.Row
    c.executescript("""CREATE TABLE IF NOT EXISTS calculs(race_id TEXT, at TEXT, start_ts INTEGER, payload TEXT, PRIMARY KEY(race_id, at));
                       CREATE TABLE IF NOT EXISTS dernier(race_id TEXT PRIMARY KEY, at TEXT, avant_depart INTEGER, payload TEXT);""")
    return c


def ecrire(chemin, obj):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))


def types_obstacle(jour):
    """Haies / steeple / cross, lus au programme PMU (la base principale ne les distingue pas). Indisponible : {}."""
    try:
        url = f"https://online.turfinfo.api.pmu.fr/rest/client/7/programme/{jour[8:]}{jour[5:7]}{jour[:4]}"
        with urllib.request.urlopen(url, timeout=25) as f:
            prog = json.load(f)["programme"]["reunions"]
        out = {}
        for ru in prog:
            for c in ru.get("courses") or []:
                s = f"{c.get('discipline')} {c.get('specialite')}".upper()
                t = "STEEPLE" if "STEEPLE" in s else "HAIES" if "HAIE" in s else "CROSS" if "CROSS" in s else None
                if t:
                    out[f"{jour.replace('-', '')}_R{ru.get('numOfficiel') or ru.get('numExterne')}_C{c.get('numOrdre') or c.get('numExterne')}"] = t
        return out
    except Exception as e:
        print({"types_obstacle": "indisponible", "error": str(e)})
        return {}


def statistiques(conn, race, r, base=None, note=None):
    """Toutes les statistiques du partant, toujours affichées (même « aucune course ») : (texte, contexte entraîneur)."""
    jour, disc = race["date"], race["discipline"]
    j, t = r.get("jockey"), r.get("trainer")
    depuis = lambda n: (dt.date.fromisoformat(jour) - dt.timedelta(days=n)).isoformat()

    def q(where, args):
        x = conn.execute(f"""SELECT COUNT(*) n, COALESCE(SUM(finish_pos<=3),0) p, COALESCE(SUM(finish_pos=1),0) w FROM runners
            JOIN races USING(race_id) WHERE {where} AND date<? AND finish_pos IS NOT NULL AND runners.status='PARTANT'""", [*args, jour]).fetchone()
        return (x["n"], x["p"], x["w"])

    txt = lambda s: "aucune course connue" if not s[0] else f"{s[1]} placé(s) sur {s[0]}, {s[2]} victoire(s)"
    lignes = []
    ensemble = base3ans.jockey_cheval(base, r["horse_key"], j, jour)
    d3 = base3ans.duo(base, disc, j, t, jour)
    if j:
        lignes.append("Jockey/cheval (3 ans) : " + base3ans.texte_jockey_cheval(ensemble) if ensemble is not None
                      else "Jockey/cheval : " + txt(q("horse_key=? AND jockey=?", (r["horse_key"], j))))
        seul_j = base3ans.seul(base, disc, "jk", j, jour)
        lignes.append("Jockey seul (3 ans) : " + base3ans.texte_stats(seul_j) if seul_j is not None
                      else "Jockey 90 j : " + txt(q("jockey=? AND discipline=? AND date>=?", (j, disc, depuis(90)))))
    if ensemble is not None:
        sur_place = [x for x in ensemble if regles.hippo_key(x[4]) == regles.hippo_key(race.get("hippodrome"))]
        lignes.append("Cheval + jockey sur cet hippodrome : " + (base3ans.texte_jockey_cheval(sur_place) if sur_place else "jamais ensemble ici"))
    if d3 is not None:
        lignes.append("Jockey/entraîneur (3 ans) : " + ("jamais ensemble" if not d3[0] else
                      f"{d3[2]} placé(s) sur {d3[0]} ({round(100 * d3[2] / d3[0])} %), {d3[1]} victoire(s)"))
    elif j and t:
        lignes.append("Jockey/entraîneur 12 mois : " + txt(q("jockey=? AND trainer=? AND date>=?", (j, t, depuis(365)))))
    ctx = None
    if t:
        stats = {}
        for cle, jours in (("d75", 75), ("d365", 365)):
            n, p, w = q("trainer=? AND date>=?", (t, depuis(jours)))
            stats[cle] = {"runs": n, "wins": w, "places": p} if n else None
        seul_t = base3ans.seul(base, disc, "tk", t, jour)
        lignes.append("Entraîneur seul (3 ans) : " + base3ans.texte_stats(seul_t) if seul_t is not None else "Entraîneur 75 j : " + ("aucune course connue" if not stats["d75"] else
                      f"{stats['d75']['places']} placé(s) sur {stats['d75']['runs']}, {stats['d75']['wins']} victoire(s)"))
        debut = conn.execute("SELECT MIN(date) FROM races WHERE status='SETTLED'").fetchone()[0]
        ctx = {"name": t, "stats": stats, "coverage_days": (dt.date.fromisoformat(jour) - dt.date.fromisoformat(debut)).days if debut else 0}
    if note is not None:
        lignes.insert(0, f"Note jockey/entraîneur/cheval : {round(10 * note, 1)}/10".replace(".", ","))
    return " · ".join(lignes), ctx


def ferrure(conn, race, x):
    """(changement depuis la dernière course connue, ferrures des deux dernières courses) ; trot seulement."""
    if race["discipline"] not in ("ATTELE", "MONTE"):
        return None, []
    avant = conn.execute("""SELECT shoes, shoes_raw FROM runners JOIN races USING(race_id) WHERE horse_key=? AND date<?
        AND runners.status='PARTANT' AND shoes IS NOT NULL AND (COALESCE(races.source,'')<>'ZETURF' OR shoes_raw IS NOT NULL)
        ORDER BY date DESC LIMIT 2""", (x["horse_key"], race["date"])).fetchall()
    chg = shoes.change(avant[0]["shoes"], avant[0]["shoes_raw"] is not None, x.get("shoes")) if avant else None
    return chg, [a["shoes"] for a in avant]


def page_course(conn, rid, type_obstacle=None, base=None):
    a = moteur.analyser(conn, rid, type_obstacle, base)
    if a is None:
        return None
    race, rrows, out, ln = a["race"], a["rows"], a["runners"], a["lines"]
    info = {x["num"]: x for x in rrows}
    names = {n: x["name"] for n, x in info.items()}
    pwin = {d["num"]: d["p_win"] for d in out}
    ref = out[0]["num"]
    fl = affichage.favorite_lines(ref, ln, names, pwin)
    for d in out:
        x = info[d["num"]]
        texte_stats, ctx = statistiques(conn, race, x, base, a["valeurs"][x["num"]].get("association"))
        d.update({"synthese": {"text": texte_stats, "tone": 0} if texte_stats else None, "trainer_ctx": ctx})
        d.update({"music": x.get("music") or "", "music_tokens": music.tokens(x.get("music")), "shoes": x.get("shoes"),
                  "blinkers": bool(x.get("blinkers")), "unraced": bool(x.get("unraced")), "age": x.get("age"), "sex": x.get("sex"),
                  "nb_races": x.get("nb_races"), "nb_wins": x.get("nb_wins"), "weight": x.get("weight"), "draw": x.get("draw"),
                  "extra_dist": x.get("extra_dist") or 0, "handicap_value": x.get("handicap_value"), "trainer": x.get("trainer"),
                  "vs_fav": "REF" if d["num"] == ref else (fl["by_num"].get(str(d["num"])) or {}).get("status")})
    try:
        exp = tournoi.analyse(conn, race, rrows, out, ln)          # sans cotes : le tournoi part des 3 premiers de la bis
    except Exception as e:
        exp = {"error": str(e)}
    for d in out:
        note = a["valeurs"][d["num"]].get("association")
        d["assoc_note"] = None if note is None else round(10 * note, 1)
        d["shoe_change"], d["ferrure_avant"] = ferrure(conn, race, info[d["num"]])
    try:
        reps = reperes.analyse(conn, race, rrows, out)            # mêmes cases que la principale
    except Exception as e:
        reps = {"status": "erreur", "error": str(e)}
    meta = {k: race.get(k) for k in ("race_id", "date", "reunion", "course", "hippodrome", "name", "discipline", "distance", "track_type",
                                     "going", "corde", "start_mode", "prize", "start_ts", "status", "source")}
    meta.update({"regle_lignes": regles.texte_regle(race), "type_obstacle": type_obstacle,
                 "model": {"version": "bis-1", "mode": "points, sans les cotes", "gbm_alpha": 0}})
    return {**meta, "runners": out, "ecartes": a["ecartes"], "combos": reps, "expert": exp, "fav_lines": {"ref_num": ref, "ref_name": names[ref], "ref_kind": "model", "ref_odds": None, **fl},
            "lines_by_horse": {str(n): affichage.horse_lines(n, ln, names) for n in names}, "lines": []}


def publier_jour(conn, reg, jour, out, maintenant=None, base=None):
    maintenant = maintenant or dt.datetime.now(dt.timezone.utc)
    ms = maintenant.timestamp() * 1000
    courses = regles.rows(conn, "SELECT race_id, start_ts, status FROM races WHERE date=? ORDER BY reunion, course", (jour,))
    if not courses:
        return 0
    types = types_obstacle(jour) if conn.execute("SELECT 1 FROM races WHERE date=? AND discipline='OBSTACLE'", (jour,)).fetchone() else {}
    resume = []
    for c in courses:
        rid = c["race_id"]
        ouverte = c["status"] != "SETTLED" and bool(c["start_ts"]) and ms < c["start_ts"]
        garde = reg.execute("SELECT avant_depart, payload FROM dernier WHERE race_id=?", (rid,)).fetchone()
        if not ouverte and garde:                       # course partie : le pronostic d'avant départ n'est plus jamais recalculé
            page, avant = json.loads(garde["payload"]), garde["avant_depart"]
            if "combos" not in page or any("ferrure_avant" not in d for d in page["runners"]):                    # cases d'information ajoutées depuis : pronostic et rangs inchangés
                frais = page_course(conn, rid, types.get(rid), base)
                if frais:
                    infos = {d["num"]: d for d in frais["runners"]}
                    page["combos"] = frais["combos"]
                    for e in (x for v in ("track", "top3", "duos") for x in page["combos"].get(v, [])):
                        e["rank"] = next((d["rank"] for d in page["runners"] if d["num"] == e["num"]), None)     # rang du pronostic figé
                    for d in page["runners"]:
                        for k in ("synthese", "trainer_ctx", "assoc_note", "shoe_change", "ferrure_avant"):
                            if d["num"] in infos:
                                d[k] = infos[d["num"]].get(k)
        else:
            page, avant = page_course(conn, rid, types.get(rid), base), int(ouverte)
            if page is None:
                continue
            if ouverte:                                # cotes et rubriques à part : seulement avant le départ, après le pronostic
                cotes.ajouter(conn, page)
            texte = json.dumps(page, ensure_ascii=False)
            at = maintenant.isoformat(timespec="seconds")
            if ouverte:
                reg.execute("INSERT OR IGNORE INTO calculs VALUES(?,?,?,?)", (rid, at, c["start_ts"], texte))
            reg.execute("INSERT OR REPLACE INTO dernier VALUES(?,?,?,?)", (rid, at, avant, texte))
        arrivee = {r["num"]: r["finish_pos"] for r in conn.execute("SELECT num, finish_pos FROM runners WHERE race_id=?", (rid,))}
        for d in page["runners"]:
            d["finish_pos"] = arrivee.get(d["num"])
        page["status"], page["pronostic_avant_depart"] = c["status"], bool(avant)
        ecrire(out / "races" / f"{rid}.json", page)
        top = page["runners"][:3]
        resume.append({**{k: page.get(k) for k in ("race_id", "date", "reunion", "course", "hippodrome", "name", "discipline", "distance", "start_ts", "status", "source")},
                       "n": len(page["runners"]), "picks": [{k: t[k] for k in ("num", "name", "role", "confidence")} for t in top],
                       "winner": next((d["num"] for d in page["runners"] if d["finish_pos"] == 1), None)})
    reg.commit()
    if resume:
        ecrire(out / f"index-{jour}.json", {"date": jour, "generated": maintenant.isoformat(timespec="seconds"), "races": resume})
    return len(resume)


def memoire(conn, reg, out):
    """Mémoire et bilan de la bis : uniquement ses pronostics faits avant le départ, face aux arrivées."""
    jours, stats = {}, {}
    for g in reg.execute("SELECT race_id, payload FROM dernier WHERE avant_depart=1").fetchall():
        page = json.loads(g["payload"])
        res = {r["num"]: r for r in regles.rows(conn, "SELECT num, name, finish_pos, status FROM runners WHERE race_id=?", (g["race_id"],))}
        arr = sorted((r for r in res.values() if r["finish_pos"]), key=lambda r: r["finish_pos"])[:5]
        if not arr:
            continue
        partis = [d for d in page["runners"] if (res.get(d["num"]) or {}).get("status") == "PARTANT"]
        picks = [{"num": d["num"], "name": d["name"], "role": d["role"], "confidence": round(d["confidence"]),
                  "finish_pos": res[d["num"]]["finish_pos"]} for d in partis[:3]]
        if not picks:
            continue
        nums, win = [p["num"] for p in picks], arr[0]["num"]
        hits = len(set(nums) & {a["num"] for a in arr[:3]})
        jours.setdefault(page["date"], []).append({**{k: page.get(k) for k in ("race_id", "reunion", "course", "hippodrome", "name", "discipline", "distance")},
            "picks": picks, "arrival": [{"pos": a["finish_pos"], "num": a["num"], "name": a["name"]} for a in arr],
            "winner_found": nums[0] == win, "winner_in_top3": win in nums, "top3_hits": hits})
        s = stats.setdefault(page["discipline"], {"races": 0, "w1": 0, "w3": 0, "rang": 0, "hits": 0})
        rang = next((i + 1 for i, d in enumerate(partis) if d["num"] == win), len(partis))
        s["races"] += 1; s["w1"] += nums[0] == win; s["w3"] += win in nums; s["rang"] += rang; s["hits"] += hits
    index = []
    for jour, l in sorted(jours.items(), reverse=True):
        l.sort(key=lambda r: (r["reunion"], r["course"]))
        ecrire(out / "memory" / f"{jour}.json", {"date": jour, "races": l})
        index.append({"date": jour, "races": len(l), "winner_top1": sum(r["winner_found"] for r in l),
                      "winner_top3": sum(r["winner_in_top3"] for r in l), "top3_hits": sum(r["top3_hits"] for r in l)})
    ecrire(out / "memory" / "index.json", {"days": index})
    ecrire(out / "stats.json", {"per_discipline": {d: {"races": s["races"], "winner_is_top1": s["w1"] / s["races"], "winner_in_top3": s["w3"] / s["races"],
        "avg_winner_rank": round(s["rang"] / s["races"], 2), "avg_top3_hits": round(s["hits"] / s["races"], 2), "updates": 0, "temperature": moteur.T,
        "gbm_alpha": 0} for d, s in stats.items()}, "calibration": [], "error_causes": []})


def main(principale, out="data", chemin_registre="bis.sqlite", trois_ans=None):
    conn, reg, out = ouvrir_principale(principale), registre(chemin_registre), pathlib.Path(out)
    if trois_ans:
        os.environ["TURF_COMBOS"] = str(trois_ans)
    base = base3ans.ouvrir(trois_ans)
    if not base:
        print({"base_3_ans": "absente"})
    now = dt.datetime.now(PARIS)
    cible = now.date() + dt.timedelta(days=1 if now.hour >= 21 else 0)
    n = publier_jour(conn, reg, cible.isoformat(), out, base=base)
    publier_jour(conn, reg, (cible - dt.timedelta(days=1)).isoformat(), out, base=base)
    days = sorted((f.stem[6:] for f in out.glob("index-*.json")), reverse=True)[:3]
    if days:
        ecrire(out / "days.json", {"latest": days[0], "days": days})
        ecrire(out / "index.json", json.loads((out / f"index-{days[0]}.json").read_text()))
    memoire(conn, reg, out)
    print({"courses": n, "jour": cible.isoformat()})


if __name__ == "__main__":
    main(*sys.argv[1:])
