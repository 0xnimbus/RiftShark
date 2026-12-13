"""Training data for the opponent-hand model (riftsim/core/learn/infer.py HandModel, spec field 'hm=REF').

Plays self-play games and, at some of each player's action decisions, writes one row per card id in the
opponent's unseen pool: hand_features (public information only) and the label (is a copy really in their hidden
hand). The label is the only use of hidden information, as the training target.

usage: python tools/hand_data.py --games 300 --workers 4 --out out/hand.npz
"""
from __future__ import annotations

import argparse
import glob
import os
import random
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _game(args):
    seed, policy, rate = args
    import train_loop
    from riftsim.core.deck import Deck
    from riftsim.core.game import Game
    from riftsim.core.learn.infer import HandInference, hand_features
    from riftsim.core.policies import make_policy
    db = train_loop._db()
    paths = sorted(glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                          "data/decks/tournament/*.json")))
    rng = random.Random(seed)
    decks = [Deck.load(p, db) for p in rng.sample(paths, 2)]
    g = Game(db, decks, seed=seed, log=False)
    pols = [make_policy(policy, seed=seed), make_policy(policy, seed=seed + 1)]
    inf = HandInference(None)
    inf.attach(g)
    X, Y = [], []
    n = 0
    while n < 4000:
        d = g.run()
        if d is None:
            break
        n += 1
        if d.kind == "action" and len(d.options) > 1 and rng.random() < rate:
            me, q = d.player, 1 - d.player
            feats = hand_features(inf, g, me)
            true = {g.objects[u].base_defn().id for u in g.players[q].hand if not g.knows(me, u)}
            for cid, (x, _) in feats.items():
                X.append(x)
                Y.append(1.0 if cid in true else 0.0)
        g.choose(pols[d.player].choose(g, d))
    return seed, X, Y


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=300)
    ap.add_argument("--seed", type=int, default=31000000)
    ap.add_argument("--policy", default="learned:gen_014")
    ap.add_argument("--rate", type=float, default=0.2)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    X, Y, G = [], [], []
    jobs = [(a.seed + i, a.policy, a.rate) for i in range(a.games)]
    with ProcessPoolExecutor(a.workers) as ex:
        for k, (seed, x, y) in enumerate(ex.map(_game, jobs)):
            X += x; Y += y; G += [seed] * len(y)
            if (k + 1) % 20 == 0 or k + 1 == len(jobs):
                np.savez(a.out, x=np.array(X, dtype=np.float32), y=np.array(Y, dtype=np.float32), game=np.array(G))
                print(f"{k + 1}/{len(jobs)} games, {len(Y)} rows, positive {np.mean(Y) if Y else 0:.3f}", flush=True)


if __name__ == "__main__":
    main()
