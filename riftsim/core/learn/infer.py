"""Opponent-hand inference for the search AIs ('inf=A' in a learned spec).

`policies.determinize` deals the opponent's hidden hand uniformly from the cards we can't see. Their play tells us
more: a player who passed with runes up probably holds a Reaction, one who ended the turn with a cheap unit in hand
probably doesn't have it. This module weighs each determinisation by how likely the opponent's recent observed
choices are with that hand, under the policy net (the same model the search uses for the opponent's moves), and the
search then plays out the most likely hands.

Only public information is used. A record keeps a copy of the position at an opponent action decision and the
choice they made (both seen by everyone). To score a hypothetical current hand H, the record's position gets the
hand H plus the cards that have left their hand since then in public view (played, discarded face up); the hidden
cards it held are put where H's cards were (deck or facedown slots). The options are then rebuilt for that hand and
the policy net gives the probability of the observed choice. Records are only used back to the opponent's last
draw or other hidden change of their hand (deck size or hand size that the public moves don't explain): before
that, the current hand doesn't determine the old one.
"""
from __future__ import annotations

import math
import random

from ..vm import Decision

_PUBLIC_GONE = ("board", "trash", "chain", "banish", "banished", "gone", "champion", "legend", "attached")


class HandInference:
    def __init__(self, pnet, alpha=1.0, mult=2, max_records=6):
        self.pnet = pnet
        self.alpha = alpha
        self.mult = max(1, mult)
        self.max_records = max_records
        self.records = []           # (snapshot, chooser, choice, hand at the time, deck size at the time)
        self._game = None
        self.calls = 0

    # ---------------------------------------------------------------- observing the real game
    def attach(self, game):
        if self._game is not game:
            self._game = game
            self.records = []
        obs = game.__dict__.get("observers")
        if obs is None:
            obs = game.observers = []
        if self.observe not in obs:
            obs.append(self.observe)

    def observe(self, game, d, choice):
        if d.kind != "action" or len(d.options) < 2:
            return
        q = d.player
        snap = game.clone(copy_rng=False)
        self.records.append((snap, q, choice, list(game.players[q].hand), len(game.players[q].deck)))
        mine = [r for r in self.records if r[1] == q]
        if len(mine) > 3 * self.max_records:
            drop = mine[0]
            self.records = [r for r in self.records if r is not drop]

    # ---------------------------------------------------------------- scoring hands
    def _public(self, game, me, u):
        o = game.objects[u]
        if o.zone in ("hand", "deck", "facedown", "rune_deck", "aside"):
            return o.zone == "hand" and game.knows(me, u)
        return True

    def usable(self, game, me):
        """The records of the opponent's choices since their hand last changed out of our sight: (snapshot,
        choice, cards that left their hand since then, all public now)."""
        q = 1 - me
        ps = game.players[q]
        n_hand, n_deck = len(ps.hand), len(ps.deck)
        cur = set(ps.hand)
        out = []
        for snap, who, choice, hand_then, deck_then in reversed(self.records):
            if who != q:
                continue
            if deck_then != n_deck:
                break
            left = [u for u in hand_then if u not in cur]
            if len(hand_then) - len(left) != n_hand or not all(self._public(game, me, u) for u in left):
                break
            out.append((snap, choice, left))
            if len(out) >= self.max_records:
                break
        return out

    def _with_hand(self, snap, q, hand):
        """A copy of `snap` where player q holds exactly `hand` (hidden cards it held go where the new ones were)."""
        s = snap.clone(copy_rng=False)
        s.rng = random.Random(0)
        ps = s.players[q]
        old = list(ps.hand)
        want = set(hand)
        incoming = [u for u in hand if u not in set(old)]
        outgoing = [u for u in old if u not in want]
        if len(incoming) != len(outgoing):
            return None
        for u, v in zip(incoming, outgoing):
            o, w = s.objects[u], s.objects[v]
            if o.zone == "deck" and u in ps.deck:
                ps.deck[ps.deck.index(u)] = v
                w.zone, w.location = "deck", None
            elif o.zone == "facedown":
                slot = None
                for bf in s.battlefields:
                    for k, x in bf.facedown.items():
                        if x == u:
                            slot = (bf, k)
                if slot is None:
                    return None
                slot[0].facedown[slot[1]] = v
                w.zone, w.controller = "facedown", q
                w.location, w.entered_stamp = o.location, o.entered_stamp
                w.hidden_at = getattr(o, "hidden_at", None)
                w.facedown_turn = getattr(o, "facedown_turn", None)
            else:
                return None
            o.zone, o.location = "hand", None
        ps.hand = list(hand)
        s.restruct()
        return s

    def log_likelihood(self, recs, q, hand):
        from ..policies import ai_options
        total = 0.0
        for snap, choice, left in recs:
            s = self._with_hand(snap, q, list(hand) + [u for u in left if u not in hand])
            if s is None:
                continue
            acts = s.legal_actions(q)
            d = Decision(q, "action", acts)
            opts = ai_options(d, s)
            if choice not in opts:
                total += math.log(1e-4)
                continue
            if len(opts) < 2:
                continue
            pr = self.pnet.probs(s, d, opts)
            total += math.log(max(pr[opts.index(choice)], 1e-6))
        return self.alpha * total

    def pick_seeds(self, game, me, rng, k, determinize):
        """k determinisation seeds, chosen without replacement from mult * k by their likelihood weight
        (Efraimidis-Spirakis keys), so the search plays out the hands the opponent's play makes likely."""
        self.attach(game)
        seeds = [rng.random() for _ in range(k * self.mult)]
        recs = self.usable(game, me)
        if not recs or self.mult == 1:
            return seeds[:k]
        self.calls += 1
        q = 1 - me
        lls = []
        for sd in seeds:
            g = determinize(game, me, random.Random(sd))
            lls.append(self.log_likelihood(recs, q, g.players[q].hand))
        top = max(lls)
        keys = []
        for sd, ll in zip(seeds, lls):
            w = math.exp(ll - top)
            u = rng.random()
            keys.append((math.log(u) / w if w > 0 else -math.inf, sd))
        keys.sort(reverse=True)
        return [sd for _, sd in keys[:k]]
