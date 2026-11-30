"""Move-for-move fingerprint of the engine, to prove a speed change plays exactly the same games.

    python tools/engine_fingerprint.py --out fp.json                # record
    python tools/engine_fingerprint.py --check fp.json              # replay the same games, compare, report speed

Plays one game per seed (deck pair, policies and seed fixed), hashes every decision's options and the chosen option,
and stores the hash, turn count and winner per game. --check fails loudly on the first game that differs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))


def _game(args):
    seed, paths, specs = args
    import train_loop
    from riftsim.core.deck import Deck
    from riftsim.core.policies import make_policy
    from riftsim.core.replay import play_game
    db = train_loop._db()
    decks = [Deck.load(p, db) for p in paths]
    h = hashlib.sha256()

    class Rec:
        def __init__(self, p):
            self.p = p

        def __getattr__(self, k):
            return getattr(self.p, k)

        def choose(self, g, d):
            o = self.p.choose(g, d)
            h.update(repr((g.turn, d.player, d.kind, list(d.options), o)).encode())
            return o
    pols = [Rec(make_policy(s, seed=seed * 11 + i)) for i, s in enumerate(specs)]
    t = time.time()
    g, _ = play_game(db, decks, seed, pols, record=False, max_turns=60, log=False)
    return {"seed": seed, "decks": [os.path.basename(p) for p in paths], "specs": specs, "hash": h.hexdigest(),
            "turn": g.turn, "winner": g.winner, "secs": time.time() - t}


def jobs(n, specs, seed0):
    import random
    import glob
    decks = sorted(glob.glob(os.path.join(ROOT, "data/decks/tournament/*.json")))
    rng = random.Random(seed0)
    return [(seed0 + i, rng.sample(decks, 2), specs) for i in range(n)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--check")
    ap.add_argument("--games", type=int, default=12)
    ap.add_argument("--seed", type=int, default=4242)
    ap.add_argument("--specs", default="learned:gen_014,greedy")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    a = ap.parse_args()
    if a.check:
        ref = json.load(open(a.check))
        js = [(r["seed"], [os.path.join(ROOT, "data/decks/tournament", d) for d in r["decks"]], r["specs"])
              for r in ref]
    else:
        js = jobs(a.games, a.specs.split(","), a.seed)
    t = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        res = list(ex.map(_game, js))
    wall = time.time() - t
    cpu = sum(r["secs"] for r in res)
    if a.check:
        bad = [(r, q) for r, q in zip(ref, res) if (r["hash"], r["turn"], r["winner"]) != (q["hash"], q["turn"], q["winner"])]
        old = sum(r["secs"] for r in ref)
        print(f"{len(res) - len(bad)}/{len(res)} games identical; game time {cpu:.1f}s vs {old:.1f}s recorded "
              f"({old / cpu:.2f}x)")
        for r, q in bad:
            print(f"  DIFFERS: seed {r['seed']} {r['decks']}: turn {r['turn']}->{q['turn']} winner {r['winner']}->{q['winner']}")
        sys.exit(1 if bad else 0)
    json.dump(res, open(a.out, "w"), indent=1)
    print(f"recorded {len(res)} games in {wall:.1f}s wall, {cpu:.1f}s game time -> {a.out}")


if __name__ == "__main__":
    main()
