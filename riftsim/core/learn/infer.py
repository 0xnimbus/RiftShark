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
    def __init__(self, pnet, alpha=1.0, mult=2, max_records=6, hand_model=None):
        self.pnet = pnet
        self.hand_model = hand_model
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
        if self.hand_model is not None:
            feats = hand_features(self, game, me)
            pr = self.hand_model.probs(feats)
            for sd in seeds:
                g = determinize(game, me, random.Random(sd))
                ids = {g.objects[u].base_defn().id for u in g.players[q].hand if not g.knows(me, u)}
                ll = 0.0
                for cid, p in pr.items():
                    base = 1 / (1 + math.exp(-feats[cid][0][0]))
                    # likelihood ratio against the uniform deal, which the sampling already follows
                    ll += math.log(p / base) if cid in ids else math.log((1 - p) / (1 - base))
                lls.append(self.alpha * ll)
        else:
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


# ---------------------------------------------------------------- learned hand model ('hm=REF')
HAND_FEATURES = ("base", "energy", "power", "unit", "spell", "gear", "reaction", "action", "hidden",
                 "avail_end", "avail_pass", "avail_other", "react_pass", "unit_end", "recs", "hand_frac")


def _logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def hand_features(inf, game, me):
    """Per card id in the opponent's unseen pool (what `me` can't see): {id: (features, representative uid)}.
    Public information only: the pool, the opponent's hidden hand size, and for each usable record whether a copy
    of the card would have been playable there (rebuilt with it in hand) and what they did instead."""
    q = 1 - me
    ps = game.players[q]
    hidden_hand = [u for u in ps.hand if not game.knows(me, u)]
    fd = [u for bf in game.battlefields for u in bf.facedown.values()
          if game.objects[u].controller == q and not game.knows(me, u)]
    pool = hidden_hand + list(ps.deck) + fd
    h, n = len(hidden_hand), len(pool)
    if not h or not n:
        return {}
    groups = {}
    for u in pool:
        groups.setdefault(game.objects[u].base_defn().id, []).append(u)
    recs = inf.usable(game, me)
    out = {}
    for cid, us in groups.items():
        k = len(us)
        miss = 1.0
        for i in range(h):
            miss *= max(0.0, (n - k - i)) / (n - i)
        d = game.objects[us[0]].base_defn()
        kw = d.keywords or {}
        f = dict.fromkeys(HAND_FEATURES, 0.0)
        f["base"] = _logit(1 - miss)
        f["energy"] = (d.energy or 0) / 5.0
        f["power"] = float(d.power or 0)
        f["unit"], f["spell"], f["gear"] = float(d.type == "unit"), float(d.type == "spell"), float(bool(d.is_gear))
        f["reaction"], f["action"], f["hidden"] = (float("reaction" in kw), float("action" in kw),
                                                   float("hidden" in kw))
        f["recs"] = len(recs) / 4.0
        f["hand_frac"] = h / 8.0
        rep = next((u for u in us if game.objects[u].zone == "deck"), us[0])
        for snap, choice, left in recs:
            av = _playable_with(inf, snap, q, rep, left)
            if not av:
                continue
            own = snap.turn_player == q
            if choice == ("end_turn",):
                f["avail_end"] += 1
                f["unit_end"] += f["unit"]
            elif choice == ("pass",):
                f["avail_pass"] += 1
                f["react_pass"] += f["reaction"] + f["action"]
            elif not (isinstance(choice, tuple) and len(choice) > 1 and choice[1] == rep):
                f["avail_other"] += 1 if own else 0.5
        out[cid] = ([f[x] for x in HAND_FEATURES], rep)
    return out


def _playable_with(inf, snap, q, u, left):
    """Would card u have had a play/hide action at this record had it been in q's hand (in place of a hidden card)?"""
    old = list(snap.players[q].hand)
    if u in old:
        hand = old
    else:
        swap = [v for v in old if v not in left]
        if not swap:
            return False
        hand = [x for x in old if x != swap[-1]] + [u]
    s = inf._with_hand(snap, q, hand)
    if s is None:
        return False
    return any(isinstance(a, tuple) and len(a) > 1 and a[0] in ("play", "hide") and a[1] == u
               for a in s.legal_actions(q))


class HandModel:
    """Logistic P(a copy of this card is in the opponent's hidden hand | hand_features)."""

    def __init__(self, d):
        self.w, self.b = d["w"], d["b"]

    @classmethod
    def load(cls, path):
        import json
        with open(path) as f:
            return cls(json.load(f))

    def probs(self, feats):
        out = {}
        for cid, (x, _) in feats.items():
            z = self.b + sum(a * b for a, b in zip(self.w, x))
            out[cid] = 1 / (1 + math.exp(-max(-30, min(30, z))))
        return out
