"""Mise en forme des lignes pour l'écran (copie indépendante)."""


def _opp(p, num):
    """Une confrontation vue du cheval `num` : adversaire, course passée, places, avantage recalculé pour aujourd'hui."""
    mine = p["a"] == num                                   # a = celui qui a fini devant
    edge = p.get("edge_a")
    return {"num": p["b"] if mine else p["a"], "name": p["b_name"] if mine else p["a_name"],
            "date": p["date"], "hippodrome": p["hippodrome"], "dist": p["dist"],
            "place": p["place_a"] if mine else p["place_b"], "opp_place": p["place_b"] if mine else p["place_a"],
            "edge": None if edge is None else (edge if mine else -edge), "unit": p.get("unit")}


def _dedupe(items, key, date_keys):
    """Garde la ligne la plus récente quand deux enregistrements décrivent la même course à ±1 jour."""
    out = {}
    for it in sorted(items, key=lambda i: max(i[k] for k in date_keys), reverse=True):
        out.setdefault(key(it), it)
    return list(out.values())


def horse_lines(num, line_data, names):
    """Lignes d'UN cheval : directes (battus / battants + décompte) et indirectes (A > B > X). Valeurs vides si pas de données."""
    pairs, chains = line_data.get("pairs", []), line_data.get("chains", [])
    k = lambda o: (o["num"], o["dist"], o["place"], o["opp_place"], (o["date"] or "")[:7])
    beat = _dedupe([_opp(p, num) for p in pairs if p["a"] == num], k, ("date",))
    lost = _dedupe([_opp(p, num) for p in pairs if p["b"] == num], k, ("date",))
    chains = _dedupe(chains, lambda c: (c["a"], c["x"], c["via"], c["dist1"], c["dist2"], c["d1"][:7], c["d2"][:7]), ("d1", "d2"))
    mk = lambda c: {"a": c["a"], "a_name": names.get(c["a"]), "x": c["x"], "x_name": names.get(c["x"]), "via": c["via"],
                    "via_num": c.get("via_num"), "d1": c["d1"], "h1": c["h1"], "dist1": c["dist1"],
                    "d2": c["d2"], "h2": c["h2"], "dist2": c["dist2"]}
    return {"beat": beat[:12], "lost": lost[:12], "beat_count": len({b["num"] for b in beat}),
            "lost_count": len({b["num"] for b in lost}),
            "beat_nums": sorted({b["num"] for b in beat}), "lost_nums": sorted({b["num"] for b in lost}), "field": max(len(names) - 1, 0),
            "indirect_up": [mk(c) for c in chains if c["x"] == num][:6],        # A > B > ce cheval
            "indirect_down": [mk(c) for c in chains if c["a"] == num][:6]}      # ce cheval > B > X


def favorite_lines(ref, line_data, names, pwin):
    """Position de chaque partant face à la référence `ref` (favori du marché), d'après les confrontations déjà calculées.
    Statuts, dans cet ordre de priorité :
      BEAT_DIRECT (a battu la référence en course), BEAT_INDIRECT (X > B > réf.), LOST_DIRECT, LOST_INDIRECT,
      MET      : se sont croisés mais sans ordre exploitable (non-classés, incident) -> pas une ligne, mais pas « Aucune ligne » ;
      NO_DATA  : l'un des deux n'a aucune course connue chez nous -> on ne peut rien conclure ;
      NONE     : « Aucune ligne », uniquement si les deux ont un historique et ne se sont jamais croisés, ni directement ni indirectement.
    Lecture seule des lignes : n'influence aucun calcul de pronostic."""
    pairs, chains = line_data.get("pairs", []), line_data.get("chains", [])
    meetings = line_data.get("meetings", [])
    hist = line_data.get("with_history")
    hist = None if hist is None else set(hist)                   # None : ancienne donnée, on ne sait pas -> comportement d'avant
    key = lambda o: (o["dist"], o["place"], o["opp_place"], (o["date"] or "")[:7])
    ckey = lambda c: (c["via"], c["dist1"], c["dist2"], c["d1"][:7], c["d2"][:7])
    mk = lambda c: {"a": c["a"], "a_name": names.get(c["a"]), "x": c["x"], "x_name": names.get(c["x"]), "via": c["via"],
                    "via_num": c.get("via_num"), "d1": c["d1"], "h1": c["h1"], "dist1": c["dist1"],
                    "d2": c["d2"], "h2": c["h2"], "dist2": c["dist2"]}
    by = {}
    for n in names:
        if n == ref:
            continue
        bd = _dedupe([_opp(p, n) for p in pairs if p["a"] == n and p["b"] == ref], key, ("date",))
        ld = _dedupe([_opp(p, n) for p in pairs if p["a"] == ref and p["b"] == n], key, ("date",))
        bi = _dedupe([c for c in chains if c["a"] == n and c["x"] == ref], ckey, ("d1", "d2"))
        li = _dedupe([c for c in chains if c["a"] == ref and c["x"] == n], ckey, ("d1", "d2"))
        mt = [m for m in meetings if {m["a"], m["b"]} == {n, ref}]
        no_hist = None if hist is None else [w for w, k in (("self", n), ("ref", ref)) if k not in hist]
        st = ("BEAT_DIRECT" if bd else "BEAT_INDIRECT" if bi else "LOST_DIRECT" if ld else "LOST_INDIRECT" if li
              else "MET" if mt else "NO_DATA" if no_hist else "NONE")
        mine = lambda m: {"date": m["date"], "hippodrome": m["hippodrome"], "dist": m["dist"],
                          "place": m["place_a"] if m["a"] == n else m["place_b"], "opp_place": m["place_b"] if m["a"] == n else m["place_a"],
                          "code": m["code_a"] if m["a"] == n else m["code_b"], "opp_code": m["code_b"] if m["a"] == n else m["code_a"]}
        by[str(n)] = {"status": st, "direct": (bd or ld)[:3], "indirect": [mk(c) for c in (bi or li)[:3]],
                      "n_direct": len(bd or ld), "n_indirect": len(bi or li),
                      "met": [mine(m) for m in mt][:3] if st == "MET" else [], "no_hist": no_hist if st == "NO_DATA" else None}
    order = {"BEAT_DIRECT": 0, "BEAT_INDIRECT": 1}
    top = sorted((int(n) for n, v in by.items() if v["status"] in order), key=lambda n: (order[by[str(n)]["status"]], -(pwin.get(n) or 0)))[:3]
    return {"by_num": by, "top": top}
