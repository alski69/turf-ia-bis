"""Cotes affichées et rubriques « Opportunités », « À surveiller » (attelé), « Outsiders ».
Appelé APRÈS le calcul du pronostic : ajoute des informations à la page, ne change ni rang, ni probabilité, ni rôle."""
from __future__ import annotations
import pathlib, sys
from . import affichage

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "cases_principale"))
from turf import features, opportunity, outsider                      # noqa: E402  (copie figée de la principale)
from turf.disciplines import SPECS                                    # noqa: E402


def ajouter(conn, page):
    rid = page["race_id"]
    race, partants = features.race_inputs(conn, rid)
    info = {x["num"]: x for x in partants}
    retenus = [d for d in page["runners"] if d["num"] in info]
    prix = sorted((info[d["num"]]["odds"], d["num"]) for d in retenus if info[d["num"]].get("odds"))
    fav_rank = {n: i + 1 for i, (_, n) in enumerate(prix)}
    for d in retenus:
        x = info[d["num"]]
        o, ref = x.get("odds"), x.get("odds_ref")
        d.update({"odds": o, "odds_ref": ref, "fav_rank": fav_rank.get(d["num"]),
                  "odds_trend": None if not (o and ref) else "down" if o < ref * 0.9 else "up" if o > ref * 1.1 else "flat"})
    page["odds_count"], page["odds_at"] = len(prix), race.get("odds_at")
    if not retenus:
        return page
    try:
        raw, lignes = features.build_raw(conn, race, partants)          # lignes calculées avec tous les partants
        z, _ = features.standardize(raw, sorted(SPECS[race["discipline"]]["weights"]))
        gardes = [info[d["num"]] for d in retenus]                      # sans les chevaux écartés (revenus ferrés)
        vus = sorted((dict(d) for d in retenus), key=lambda d: d["rank"])
        names = {n: x["name"] for n, x in info.items()}
        # référence : favori du marché ; s'il n'y en a pas, ou s'il a été écarté, le n°1 de la bis
        marche = min(((x["odds"], n) for n, x in info.items() if x.get("odds")), default=None)
        kind, ref = ("market", marche[1]) if marche and marche[1] in fav_rank else ("model", vus[0]["num"])
        fl = affichage.favorite_lines(ref, lignes, names, {d["num"]: d["p_win"] for d in vus})
        fav_lines = {"ref_num": ref, "ref_name": names.get(ref), "ref_kind": kind,
                     "ref_odds": info[ref].get("odds") if kind == "market" else None, **fl}
    except Exception as e:                                              # jamais bloquant
        print({"cases_cotes": rid, "error": str(e)})
        return page
    calculs = {"opportunities": lambda: opportunity.analyse(conn, race, gardes, vus, fav_lines),
               "outsiders": lambda: outsider.analyse(race, vus, z, info, fav_lines, {}),   # aucun taux mesuré pour la bis
               "watch": lambda: outsider.watch(race, vus, z, info)}
    for cle, f in calculs.items():
        try:
            page[cle] = f()
        except Exception as e:
            print({"cases_cotes": rid, "case": cle, "error": str(e)})
            page[cle] = {"status": "error", "error": str(e)}
    return page
