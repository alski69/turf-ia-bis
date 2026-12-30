"""Notre base de 3 ans (combos.sqlite : jockey / cheval / entraîneur), lue en lecture seule.
Comptée seulement si elle s'arrête AVANT le jour de la course (aucune course future)."""
from __future__ import annotations
import json, re, sqlite3, unicodedata
from .regles import hippo_key


def nkey(name):
    """Clé d'une personne : NOM DE FAMILLE|initiale (« A. BARRIER » = « ANTONY BARRIER »). Sans accents."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().upper()
    p = re.sub(r"[^A-Z ]", " ", s).split()
    if not p:
        return None
    return (p[-1] if len(p) > 1 else p[0]) + "|" + (p[0][:1] if len(p) > 1 else "")


def ouvrir(chemin):
    if not chemin:
        return None
    try:
        c = sqlite3.connect(f"file:{chemin}?mode=ro", uri=True)
        fin = json.loads(c.execute("SELECT v FROM meta WHERE k='as_of'").fetchone()[0])
        return c, fin
    except (sqlite3.Error, TypeError):
        return None


def jockey_cheval(base, horse_key, jockey, jour):
    """Toutes les courses du cheval avec ce jockey, récentes d'abord : [date, place, distance, incident, hippodrome]."""
    if not base or not jockey or not base[1] < jour:
        return None
    out = []
    for hp, texte in base[0].execute("SELECT hippo, rides_json FROM combos WHERE kind='J' AND horse_key=? AND who=?", (horse_key, nkey(jockey))):
        out += [[x[0], x[1], x[2], x[3], hp] for x in json.loads(texte) if x[0] < jour]
    return sorted(out, reverse=True)


def duo(base, disc, jockey, trainer, jour):
    """(courses, victoires, placés) du duo jockey / entraîneur sur 3 ans."""
    if not base or not (jockey and trainer) or not base[1] < jour:
        return None
    return base[0].execute("SELECT n, wins, podiums FROM duo WHERE disc=? AND jk=? AND tk=? AND hippo=''",
                           (disc, nkey(jockey), nkey(trainer))).fetchone() or (0, 0, 0)


_SEULS = {}


def seul(base, disc, qui, nom, jour):
    """(courses, victoires, placés) d'un jockey (qui='jk') ou d'un entraîneur (qui='tk') seul, sur 3 ans."""
    if not base or not nom or not base[1] < jour:
        return None
    cle = (base[0], qui)
    if cle not in _SEULS:
        col = {"jk": "jk", "tk": "tk"}[qui]
        _SEULS[cle] = {(d, k): (n, w, p) for d, k, n, w, p in base[0].execute(
            f"SELECT disc, {col}, SUM(n), SUM(wins), SUM(podiums) FROM duo WHERE hippo='' GROUP BY disc, {col}")}
    return _SEULS[cle].get((disc, nkey(nom)), (0, 0, 0))


def texte_stats(s, vide="aucune course connue"):
    if not s or not s[0]:
        return vide
    return f"{s[2]} placé(s) sur {s[0]} ({round(100 * s[2] / s[0])} %), {s[1]} victoire(s)"


def placees(courses):
    """(placés, courses terminées, victoires, incidents)"""
    finies = [x for x in courses if not x[3]]
    return (sum(1 for x in finies if 0 < x[1] <= 3), len(finies), sum(1 for x in finies if x[1] == 1), len(courses) - len(finies))


def texte_jockey_cheval(courses):
    if not courses:
        return "jamais ensemble sur 3 ans"
    p, n, w, inc = placees(courses)
    t = f"{p} placé(s) sur {n}" + (f" ({round(100 * p / n)} %)" if n else "") + f", {w} victoire(s)"
    if inc:
        t += f", plus {inc} disqualification(s)/arrêt(s)"
    der = [x for x in courses if not x[3]][:5]
    if n > 5:
        t += f" ; 5 dernières terminées : {sum(1 for x in der if 0 < x[1] <= 3)} placé(s)"
    return t
