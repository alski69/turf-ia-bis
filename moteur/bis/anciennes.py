"""Ajoute aux lignes les courses à l'étranger déjà relevées sur ZEturf (base horspmu de la principale, lue seule).
Écrit UNIQUEMENT dans la copie de travail de la base principale, jamais dans la base publiée."""
from __future__ import annotations
import datetime as dt, sqlite3, sys
from .regles import hippo_key


def ajouter(copie, horspmu, jours):
    """Pour les partants des courses étrangères (ZEturf) des `jours` : verse leurs courses absentes de l'historique."""
    c = sqlite3.connect(copie)
    z = sqlite3.connect(f"file:{horspmu}?mode=ro", uri=True)
    q = ",".join("?" * len(jours))
    cles = [k for (k,) in c.execute(f"""SELECT DISTINCT x.horse_key FROM runners x JOIN races r USING(race_id)
        WHERE r.date IN ({q}) AND r.source='ZETURF' AND x.status='PARTANT'""", jours) if k]
    connu = {}                                  # cheval -> jours où il a déjà une course chez nous (jamais de doublon)
    courses = {}
    for k in cles:
        connu[k] = {d for (d,) in c.execute("SELECT h.date FROM hist_results x JOIN hist_races h USING(hist_id) WHERE x.horse_key=?", (k,))}
        for d, hippo, n, disc, dist in z.execute("SELECT date, hippo, course, discipline, distance FROM zrides WHERE horse_key=? AND date<?", (k, min(jours))):
            if d not in connu[k]:
                courses[(d, hippo, n)] = (disc, dist)
    ajoutees = 0
    for (d, hippo, n), (disc, dist) in courses.items():
        hid = f"ZR|{d}|{hippo_key(hippo)}|{n}"
        partants = z.execute("SELECT horse_key, place FROM zrides WHERE date=? AND hippo=? AND course=?", (d, hippo, n)).fetchall()
        jour = dt.date.fromisoformat(d)                  # un des partants a déjà une course à un jour près : pas de doublon
        autour = [(jour + dt.timedelta(days=i)).isoformat() for i in (-1, 0, 1)]
        marques = ",".join("?" * len(partants))
        if c.execute(f"""SELECT 1 FROM hist_results x JOIN hist_races h USING(hist_id) WHERE x.horse_key IN ({marques})
                AND h.date IN (?,?,?) AND h.hist_id NOT LIKE 'ZR|%' LIMIT 1""", [p[0] for p in partants] + autour).fetchone():
            continue
        ajoutees += 1
        c.execute("INSERT OR IGNORE INTO hist_races(hist_id,date,hippodrome,discipline,distance,field_size) VALUES(?,?,?,?,?,?)",
                  (hid, d, hippo, disc, dist, len(partants)))
        c.executemany("INSERT OR IGNORE INTO hist_results(hist_id,horse_key,place,code) VALUES(?,?,?,'OK')", [(hid, k, p) for k, p in partants])
    c.commit()
    print({"courses_zeturf_ajoutees": ajoutees, "chevaux_etrangers": len(cles)})
    return ajoutees


if __name__ == "__main__":
    from zoneinfo import ZoneInfo
    auj = dt.datetime.now(ZoneInfo("Europe/Paris")).date()
    ajouter(sys.argv[1], sys.argv[2], [auj.isoformat(), (auj + dt.timedelta(days=1)).isoformat()])
