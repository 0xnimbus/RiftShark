"""Instruction set for card effects. Nested instructions (If, ForEach, May ...) compile to flat code.

Conventions
- `amount` / `n` values may be ints, Ref("var") or callables (game, ctx) -> int.
- `targets` may be a Ref to a chosen uid / list of uids, a Sel (all matching objects), or a list.
- Most instructions that affect objects accept both a single uid and a list.
"""
from __future__ import annotations

import copy
import itertools

from .selectors import Sel
from .vm import Decision, Instr, Jump, JumpIf, Label, Ref, compile_effect, new_label, val


def _uids(game, ctx, t):
    v = val(game, ctx, t)
    if isinstance(v, Sel):
        return v.candidates(game, ctx)
    if v is None:
        return []
    st = ctx.vars.get("__ev_stamps") if ctx is not None else None
    if isinstance(v, (list, tuple, set)):
        return [u for u in v if u is not None and u in game.objects and not (st and _new_object(game, st, u))]
    return [v] if v in game.objects and not (st and _new_object(game, st, v)) else []


def _new_object(game, stamps, u):
    """The trigger's event object left the board and came back since the trigger happened (CR 124)."""
    s = stamps.get(u)
    if s is None:
        return False
    o = game.objects[u]
    return o.zone == "board" and o.entered_stamp != s


def _player(game, ctx, p):
    v = val(game, ctx, p)
    if v is None:
        return ctx.controller
    if v == "opponent":
        return game.opponent(ctx.controller)
    return v


# ------------------------------------------------------------------ control flow
class If(Instr):
    def __init__(self, cond, then, els=None):
        self.cond, self.then, self.els = cond, then if isinstance(then, list) else [then], (els if isinstance(els, list) else [els]) if els else []

    def compile(self, out, counter):
        l_else, l_end = new_label(counter, "else"), new_label(counter, "endif")
        out.append(JumpIf(self.cond, l_else, negate=True))
        for i in self.then:
            i.compile(out, counter)
        out.append(Jump(l_end))
        out.append(Label(l_else))
        for i in self.els:
            i.compile(out, counter)
        out.append(Label(l_end))


class Block(Instr):
    def __init__(self, body):
        self.body = body

    def compile(self, out, counter):
        for i in self.body:
            i.compile(out, counter)


class _LoopInit(Instr):
    def __init__(self, var, items):
        self.var, self.items = var, items

    def run(self, game, ctx):
        ctx.vars["__loop_" + self.var] = list(_uids(game, ctx, self.items)) if not isinstance(val(game, ctx, self.items), int) else list(range(val(game, ctx, self.items)))
        ctx.vars["__i_" + self.var] = 0
        return None


class _LoopNext(Instr):
    """Jump to end when exhausted, else set var and continue."""

    def __init__(self, var, l_end):
        self.var, self.target = var, l_end

    def run(self, game, ctx):
        items, i = ctx.vars["__loop_" + self.var], ctx.vars["__i_" + self.var]
        if i >= len(items):
            return self.target
        ctx.vars[self.var] = items[i]
        ctx.vars["__i_" + self.var] = i + 1
        return None


class ForEach(Instr):
    """ForEach('u', Sel(...) or Ref or int, body). The uid list is fixed when the loop starts."""

    def __init__(self, var, items, body):
        self.var, self.items, self.body = var, items, body if isinstance(body, list) else [body]

    def compile(self, out, counter):
        l_top, l_end = new_label(counter, "loop"), new_label(counter, "endloop")
        out.append(_LoopInit(self.var, self.items))
        out.append(Label(l_top))
        out.append(_LoopNext(self.var, l_end))
        for i in self.body:
            i.compile(out, counter)
        out.append(Jump(l_top))
        out.append(Label(l_end))


class Times(Instr):
    """Repeat body N times (N evaluated once)."""

    def __init__(self, n, body):
        self.n, self.body = n, body if isinstance(body, list) else [body]

    def compile(self, out, counter):
        var = new_label(counter, "__times")
        ForEach(var, self.n, self.body).compile(out, counter)


class RepeatBody(Instr):
    """Execute body once plus once per Repeat cost paid (ctx.repeat)."""

    def __init__(self, body):
        self.body = body if isinstance(body, list) else [body]

    def compile(self, out, counter):
        Times(lambda g, c: 1 + c.repeat, self.body).compile(out, counter)


class SetVar(Instr):
    def __init__(self, name, value):
        self.name, self.value = name, value

    def run(self, game, ctx):
        ctx.vars[self.name] = val(game, ctx, self.value)
        return None


class Do(Instr):
    """Run an arbitrary python function f(game, ctx). Escape hatch for odd cards (must be deterministic
    and must not need decisions)."""

    def __init__(self, fn, label=""):
        self.fn, self.label = fn, label

    def run(self, game, ctx):
        self.fn(game, ctx)
        return None


# ------------------------------------------------------------------ decisions
class AskYesNo(Instr):
    """'You may ...' decided on resolution. Stores bool in ctx.vars[out]."""

    def __init__(self, out="may", label="You may", player=None, cond=None):
        self.out, self.label, self.player, self.cond = out, label, player, cond

    def run(self, game, ctx):
        if self.cond is not None and not self.cond(game, ctx):
            ctx.vars[self.out] = False         # "you may pay ..." when the cost can't be paid: not a choice
            return None
        return Decision(_player(game, ctx, self.player), "yesno", [True, False], out=self.out, labels=["yes: " + self.label, "no"])


class May(Instr):
    """May(body, label): ask yes/no, run body if yes."""

    def __init__(self, body, label="you may", player=None, out=None):
        self.body, self.label, self.player = body if isinstance(body, list) else [body], label, player
        self.out = out

    def compile(self, out, counter):
        var = self.out or new_label(counter, "__may")
        cond = None
        first = self.body[0] if self.body else None
        if isinstance(first, PayResources):
            # "you may pay X and/to ...": only offered when X can be paid (CR 445.2, a cost that can't be paid
            # can't be chosen)
            def cond(game, ctx, pr=first):
                e = val(game, ctx, pr.energy)
                pw = [val(game, ctx, p) for p in pr.power]
                vs = game.optional_cost_variants(ctx.controller, e, pw) if ctx.vars.get("__optional_cost") else [(e, pw)]
                return any(game.can_pay(ctx.controller, ve, vp, purpose={"kind": "effect", "uid": ctx.source}) for ve, vp in vs)
        elif isinstance(first, Discard):
            # "you may discard N to ...": not offered without N cards in hand
            def cond(game, ctx, dc=first):
                return len(game.players[_player(game, ctx, dc.player)].hand) >= max(1, val(game, ctx, dc.n) or 0)
        out.append(AskYesNo(var, self.label, self.player, cond=cond))
        If(Ref(var), self.body).compile(out, counter)


class Choose(Instr):
    """Choose n objects matching `sel` (or from an explicit list). Result stored in ctx.vars[out]:
    a single uid when n == 1, else a tuple. `up_to` allows fewer (including 0).
    When a chosen object is required but none exists, stores None (instruction using it is ignored).
    `targeted` marks the choice as targeting (Deflect costs, 'when you choose me' triggers, hidden restrictions)."""

    def __init__(self, sel, out="t", n=1, up_to=False, player=None, targeted=True, label=None, distinct=True, allow_none=False,
                 same_loc=False, combo_pred=None):
        # "up to three units at the same location" (Bellows Breath): a group of targets that must share a location
        # (CR 355.11), not a location chosen first.
        if isinstance(sel, Sel) and sel.where == "loc:__tloc" and n != 1:
            sel = copy.copy(sel)
            sel.where = None
            same_loc = True
        self.sel, self.out, self.n, self.up_to, self.player = sel, out, n, up_to, player
        self.targeted, self.label, self.distinct, self.allow_none = targeted, label, distinct, allow_none
        self.same_loc = same_loc
        # combo_pred(game, ctx, picks) -> bool: a limit on the group as a whole ("any number of units ... with total
        # Might 4 or less": Fox-Fire, Decree of Discord, Tricksy Tentacles); checked as the targets are chosen
        self.combo_pred = combo_pred

    def run(self, game, ctx):
        r = self._run(game, ctx)
        if r is None:
            _record_pick(ctx, ctx.vars.get(self.out))
        return r

    def resume(self, game, ctx, choice):
        _record_pick(ctx, choice)
        return None

    def _run(self, game, ctx):
        p = _player(game, ctx, self.player)
        sel = self.sel
        if callable(sel) and not isinstance(sel, Sel):
            sel = list(sel(game, ctx) or [])          # an explicit list computed now (e.g. "two of them")
        cands = game.choice_candidates(ctx, sel, targeted=self.targeted)
        if self.targeted and isinstance(sel, Sel):
            cands = game._tomb_filter(ctx, cands)        # Sandswept Tomb (FlowMixin._tomb_filter)
            cands = game._chosen_less_filter(ctx, cands)  # "costs [N] less if you choose X" (Undying Loyalty)
        if isinstance(sel, Sel) and sel.other:
            # "another unit": not one already chosen by this spell/ability (nor its source)
            picked = ctx.vars.get("__picked", ())
            cands = [u for u in cands if u not in picked]
        n = val(game, ctx, self.n)
        if n == 1 and not self.up_to:
            if not cands:
                ctx.vars[self.out] = None
                return None
            if len(cands) == 1 and not self.allow_none:
                ctx.vars[self.out] = cands[0]
                return None
            opts = list(cands) + ([None] if self.allow_none else [])
            return Decision(p, "choose", opts, out=self.out,
                            labels=[game.label(u) for u in cands] + (["none"] if self.allow_none else []),
                            info={"sel": repr(self.sel), "label": self.label or ""})
        # multi choice
        maxn = min(n, len(cands))
        opts = []
        lo = 0 if self.up_to else maxn
        if self.same_loc:
            # combinations within each location only (a group sharing one location), each listed once
            groups = {}
            for u in cands:
                groups.setdefault(game.objects[u].location, []).append(u)
            seen = set()
            for k in range(lo, maxn + 1):
                for v in groups.values():
                    for c in itertools.combinations(v, k):
                        if c not in seen:
                            seen.add(c)
                            opts.append(c)
        else:
            for k in range(lo, maxn + 1):
                opts += [tuple(c) for c in itertools.combinations(cands, k)]
        if self.combo_pred is not None:
            opts = [o for o in opts if self.combo_pred(game, ctx, o)]
        if not opts and self.same_loc:
            groups = {}
            for u in cands:
                groups.setdefault(game.objects[u].location, []).append(u)
            k = min(n, max(len(v) for v in groups.values())) if groups else 0
            opts = [tuple(c) for v in groups.values() for c in itertools.combinations(v, k)] or [()]
        if len(opts) == 1:
            ctx.vars[self.out] = opts[0]
            return None
        return Decision(p, "choose_many", opts, out=self.out,
                        labels=[", ".join(game.label(u) for u in o) or "none" for o in opts],
                        info={"sel": repr(self.sel), "label": self.label or ""})


def _record_pick(ctx, v):
    vs = v if isinstance(v, tuple) else ((v,) if v is not None else ())
    if vs:
        ctx.vars["__picked"] = tuple(ctx.vars.get("__picked", ())) + tuple(vs)


class ChooseLocation(Instr):
    """Choose a battlefield (or base). Stores location tuple in ctx.vars[out]."""

    def __init__(self, out="loc", kinds=("bf",), pred=None, player=None, label="Choose a battlefield", include_bases=False,
                 targeted=False):
        self.out, self.kinds, self.pred, self.player, self.label, self.include_bases = out, kinds, pred, player, label, include_bases
        # targeted: the battlefield is a target ("choose a battlefield", "units at a battlefield"; CR 170.7, 355.10.b),
        # not a destination ("move it to a battlefield", "play it to a battlefield" don't target)
        self.targeted = targeted

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        locs = [("bf", i) for i in range(len(game.battlefields))]
        if self.include_bases:
            locs += [("base", q) for q in range(len(game.players))]
        if self.pred:
            locs = [l for l in locs if self.pred(game, ctx, l)]
        if self.targeted and ctx.target_bf is not None:
            # CR 811.1.d.2-3: a card played from facedown chooses at the battlefield it was hidden at (a play effect:
            # only while its source is still on the board to tell where that was, 811.1.d.3.a)
            locs = [] if game.hidden_source_gone(ctx) else [l for l in locs if l == ctx.target_bf]
        if not locs:
            ctx.vars[self.out] = None
            return None
        if len(locs) == 1:
            ctx.vars[self.out] = locs[0]
            return None
        return Decision(p, "choose_location", locs, out=self.out, labels=[game.loc_name(l) for l in locs], info={"label": self.label})


class ChooseMode(Instr):
    """Choose one of several labelled bodies. Modes: list of (label, body)."""

    def __init__(self, modes, out=None, player=None, exclude_used=False, legal_only=False):
        self.modes, self.out, self.player, self.exclude_used = modes, out, player, exclude_used
        self.legal_only = legal_only      # finalize-time pick: modes whose targets can't be chosen aren't offered

    def compile(self, out, counter):
        var = self.out or new_label(counter, "__mode")
        out.append(_ModeAsk(self.modes, var, self.player, self.exclude_used, self.legal_only))
        l_end = new_label(counter, "endmode")
        for idx, (label, body) in enumerate(self.modes):
            l_next = new_label(counter, "mode")
            out.append(JumpIf(lambda g, c, idx=idx, var=var: c.vars.get(var) == idx, l_next, negate=True))
            for i in (body if isinstance(body, list) else [body]):
                i.compile(out, counter)
            out.append(Jump(l_end))
            out.append(Label(l_next))
        out.append(Label(l_end))


class ModeDispatch(Instr):
    """Run the body of the mode already chosen into `var` (the choice was made as the item was finalized, CR 355.3)."""

    def __init__(self, var, bodies):
        self.var, self.bodies = var, bodies

    def compile(self, out, counter):
        l_end = new_label(counter, "endmode")
        for idx, body in enumerate(self.bodies):
            l_next = new_label(counter, "mode")
            out.append(JumpIf(lambda g, c, idx=idx, var=self.var: c.vars.get(var) == idx, l_next, negate=True))
            for i in (body if isinstance(body, list) else [body]):
                i.compile(out, counter)
            out.append(Jump(l_end))
            out.append(Label(l_next))
        out.append(Label(l_end))


class _ModeAsk(Instr):
    def __init__(self, modes, out, player, exclude_used, legal_only=False):
        self.modes, self.out, self.player, self.exclude_used = modes, out, player, exclude_used
        self.legal_only = legal_only

    def _legal(self, game, ctx, body):
        """CR 355.8 / 403.3: a mode needs valid choices for all of its targets."""
        for i in (body if isinstance(body, list) else [body]):
            if isinstance(i, Choose) and isinstance(i.sel, Sel) and not i.up_to and not i.allow_none:
                if not game.choice_candidates(ctx, i.sel, targeted=i.targeted):
                    return False
        return True

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        idxs = list(range(len(self.modes)))
        if self.legal_only:
            ok = [i for i in idxs if self._legal(game, ctx, self.modes[i][1])]
            idxs = ok or idxs
        if self.exclude_used:
            used = game.turn_memo.setdefault(("modes", ctx.source), set())
            idxs = [i for i in idxs if i not in used]
            if not idxs:
                ctx.vars[self.out] = -1
                return None
        return Decision(p, "mode", idxs, out=self.out, labels=[self.modes[i][0] for i in idxs])

    def resume(self, game, ctx, choice):
        if self.exclude_used:
            game.turn_memo.setdefault(("modes", ctx.source), set()).add(choice)
        return None


class ChoosePlayer(Instr):
    def __init__(self, out="p", opponent=True):
        self.out, self.opponent = out, opponent

    def run(self, game, ctx):
        ps = [q for q in range(len(game.players)) if not (self.opponent and q == ctx.controller)]
        if len(ps) == 1:
            ctx.vars[self.out] = ps[0]
            return None
        return Decision(ctx.controller, "choose_player", ps, out=self.out, labels=[f"P{q}" for q in ps])


class ChooseFromList(Instr):
    """Generic choice among explicit options (e.g. cards looked at). `options` -> list."""

    def __init__(self, options, out, n=1, up_to=False, player=None, labels=None, label="", min_n=0):
        self.options, self.out, self.n, self.up_to, self.player, self.labels, self.label = options, out, n, up_to, player, labels, label
        self.min_n = min_n

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        opts = list(val(game, ctx, self.options) or [])
        n = val(game, ctx, self.n)
        if n == 1 and not self.up_to:
            if not opts:
                ctx.vars[self.out] = None; return None
            if len(opts) == 1:
                ctx.vars[self.out] = opts[0]; return None
            return Decision(p, "pick", opts, out=self.out, labels=[game.label(o) for o in opts], info={"label": self.label})
        maxn = min(n, len(opts))
        combos = []
        lo = min(val(game, ctx, self.min_n) or 0, maxn) if self.up_to else maxn
        for k in range(lo, maxn + 1):
            combos += [tuple(c) for c in itertools.combinations(opts, k)]
        if len(combos) <= 1:
            ctx.vars[self.out] = combos[0] if combos else ()
            return None
        return Decision(p, "pick_many", combos, out=self.out, labels=[", ".join(game.label(u) for u in o) or "none" for o in combos], info={"label": self.label})


# ------------------------------------------------------------------ game actions
class Draw(Instr):
    def __init__(self, n=1, player=None):
        self.n, self.player = n, player

    def run(self, game, ctx):
        game.do_draw(_player(game, ctx, self.player), val(game, ctx, self.n), ctx)
        return None


class Deal(Instr):
    """Deal `amount` damage to each target (a single Deal action per target set)."""

    def __init__(self, amount, targets, source=None, each=True):
        self.amount, self.targets, self.source, self.each = amount, targets, source, each

    def run(self, game, ctx):
        us = _uids(game, ctx, self.targets)
        amt = val(game, ctx, self.amount)
        if not us or amt is None:
            return None
        src = val(game, ctx, self.source) if self.source is not None else None
        game.do_deal(us, amt, ctx, source_uid=src)
        return None


def split_cap(amount):
    """Most targets a Split can choose: its initial damage, Bonus Damage included (CR 355.14.c, 715.3)."""
    def cap(g, c):
        return max(1, (val(g, c, amount) or 0) + g.split_bonus(c))
    cap.at_finalize = True            # the initial damage when the item is played: chosen as it's finalized (355.14.b)
    return cap


class Split(Instr):
    """Deal `amount` damage split among chosen targets (targets chosen earlier into Ref). Splits
    as evenly-lethal as the controller decides; the AI uses a greedy lethal-first split."""

    def __init__(self, amount, targets, source=None):
        self.amount, self.targets, self.source = amount, targets, source

    def run(self, game, ctx):
        us = [u for u in _uids(game, ctx, self.targets) if game.objects[u].zone == "board"]
        amt = val(game, ctx, self.amount)
        if not us or not amt or amt <= 0:
            return None
        amt += game.split_bonus(ctx, us)      # Bonus Damage is added to the amount to split (CR 715.3)
        ctx.vars["__split_amt"] = amt
        if len(us) > amt:
            # CR 355.14.h: more targets than damage: the controller picks which stay targets (exactly `amt` of them)
            opts = [tuple(c) for c in itertools.combinations(us, amt)]
            ctx.vars["__split_stage"] = "targets"
            return Decision(ctx.controller, "choose_many", opts, labels=[", ".join(game.label(u) for u in o) for o in opts],
                            info={"label": "targets that keep receiving damage"})
        return self._divide(game, ctx, tuple(us))

    def _divide(self, game, ctx, us):
        amt = ctx.vars["__split_amt"]
        plans = _compositions(amt, len(us))
        if len(plans) == 1:
            return self._deal(game, ctx, us, plans[0])
        ctx.vars["__split_stage"] = "divide"
        ctx.vars["__split_us"] = us
        labels = [", ".join(f"{game.label(u)}: {a}" for u, a in zip(us, pl)) for pl in plans]
        return Decision(ctx.controller, "split_damage", plans, labels=labels, info={"targets": us, "amount": amt})

    def _deal(self, game, ctx, us, plan):
        src = val(game, ctx, self.source) if self.source is not None else None
        for u, a in zip(us, plan):
            if a > 0:
                game.do_deal([u], a, ctx, source_uid=src, bonus=False)
        return None

    def resume(self, game, ctx, choice):
        if ctx.vars.get("__split_stage") == "targets":
            return self._divide(game, ctx, tuple(choice))
        return self._deal(game, ctx, ctx.vars["__split_us"], choice)


def _compositions(n, k):
    """Ways to divide n damage among k targets, each getting at least 1 (CR 355.14.f-g)."""
    if k == 0:
        return []
    if k == 1:
        return [(n,)]
    out = []
    for first in range(1, n - k + 2):
        for rest in _compositions(n - first, k - 1):
            out.append((first,) + rest)
    return out


class Kill(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        us = _uids(game, ctx, self.targets)
        if us:
            game.do_kill(us, ctx)
        return None


class Buff(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.do_buff(u, ctx)
        return None


class SpendBuff(Instr):
    """Spend a buff from target(s); stores whether a buff was spent in ctx.vars[out]."""

    def __init__(self, targets, out="spent"):
        self.targets, self.out = targets, out

    def run(self, game, ctx):
        ok = False
        for u in _uids(game, ctx, self.targets):
            if game.do_spend_buff(u, ctx):
                ok = True
        ctx.vars[self.out] = ok
        return None


class Stun(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        batch = game.tick()             # the units this instruction stuns are stunned together
        for u in _uids(game, ctx, self.targets):
            game.do_stun(u, ctx, batch=batch)
        return None


class Ready(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.do_ready(u, ctx)
        return None


class Exhaust(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        b = game.tick()
        for u in _uids(game, ctx, self.targets):
            game.do_exhaust(u, ctx, batch=b)
        return None


class Heal(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.do_heal(u, ctx)
        return None


class Banish(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        us = _uids(game, ctx, self.targets)
        if us:
            game.do_banish(us, ctx)
        return None


def _distinct_combos(game, pool, n):
    """Every way to pick n cards from pool, once per distinct outcome: copies of the same card that nobody can
    tell apart (same card, same revealed state) give the same result, so only one of them is offered."""
    seen, out = set(), []
    for c in itertools.combinations(pool, n):
        key = tuple(sorted((game.objects[u].defn.id, tuple(sorted(q for q, m in game.known.items() if u in m))) for u in c))
        if key not in seen:
            seen.add(key)
            out.append(tuple(c))
    return out


class Discard(Instr):
    """Discard n cards chosen by the player (asks when there is a choice)."""

    def __init__(self, n=1, player=None, out="discarded"):
        self.n, self.player, self.out = n, player, out

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        n = val(game, ctx, self.n)
        hand = game.players[p].hand
        if n >= len(hand):
            ctx.vars[self.out] = tuple(hand)
            game.do_discard(p, list(hand), ctx)
            return None
        opts = _distinct_combos(game, hand, n)
        if len(opts) == 1:
            return self.resume(game, ctx, opts[0])
        return Decision(p, "discard", opts, out=self.out, labels=[", ".join(game.label(u) for u in o) for o in opts])

    def resume(self, game, ctx, choice):
        game.do_discard(_player(game, ctx, self.player), list(choice), ctx)
        return None


class DiscardChosen(Instr):
    def __init__(self, targets, player=None):
        self.targets, self.player = targets, player

    def run(self, game, ctx):
        us = _uids(game, ctx, self.targets)
        if us:
            game.do_discard(game.objects[us[0]].owner, us, ctx)
        return None


class Recycle(Instr):
    """Recycle chosen objects (Ref/list) or `n` cards from a zone chosen by the player."""

    def __init__(self, targets=None, n=None, zone="trash", player=None, out="recycled"):
        self.targets, self.n, self.zone, self.player, self.out = targets, n, zone, player, out

    def run(self, game, ctx):
        if self.targets is not None:
            us = _uids(game, ctx, self.targets)
            if us:
                ctx.vars["__rcy"] = {"all": list(us), "order": [], "left": [u for u in us if _is_rune(game, u)]}
                return self._next_rune(game, ctx)
            return None
        p = _player(game, ctx, self.player)
        n = val(game, ctx, self.n)
        pool = [u for u, o in game.objects.items() if o.zone == self.zone and o.owner == p and not o.defn.is_token]
        if len(pool) <= n:
            game.do_recycle(pool, ctx)
            return None
        opts = _distinct_combos(game, pool, n)
        if len(opts) == 1:
            return self.resume(game, ctx, opts[0])
        return Decision(p, "recycle", opts, out=self.out, labels=[", ".join(game.label(u) for u in o) for o in opts])

    def _next_rune(self, game, ctx):
        """CR 417.5.a: runes recycled together go to the bottom of the rune deck in the order their owner chooses
        (other cards go in a random order, 417.5). Runes of one domain are interchangeable, so the owner picks a
        domain for the next place until one domain is left."""
        st = ctx.vars["__rcy"]
        while st["left"]:
            doms = {}
            for u in st["left"]:
                doms.setdefault(_rune_domain(game, u), u)
            if len(doms) == 1:
                st["order"] += st["left"]
                st["left"] = []
                break
            owner = game.objects[st["left"][0]].owner
            opts = list(doms.values())
            n = len(st["order"])
            return Decision(owner, "recycle_order", opts, out="__rcy_pick",
                            labels=[f"{game.label(u)} next ({n + 1} of {n + len(st['left'])} runes going to the bottom)"
                                    for u in opts], info={"label": "Order the recycled runes (top to bottom)"})
        runes = set(st["order"])
        game.do_recycle([u for u in st["all"] if u not in runes], ctx, rune_order=st["order"])
        return None

    def resume(self, game, ctx, choice):
        st = ctx.vars.get("__rcy")
        if self.targets is not None and st is not None and st["left"]:
            dom = _rune_domain(game, choice)
            u = choice if choice in st["left"] else next(x for x in st["left"] if _rune_domain(game, x) == dom)
            st["left"].remove(u)
            st["order"].append(u)
            return self._next_rune(game, ctx)
        game.do_recycle(list(choice), ctx)
        return None


def _is_rune(game, u):
    o = game.objects.get(u)
    return o is not None and o.defn.type == "rune"


def _rune_domain(game, u):
    return tuple(game.objects[u].defn.domains or ())


class Burn(Instr):
    def __init__(self, n=1, player=None):
        self.n, self.player = n, player

    def run(self, game, ctx):
        game.do_burn(_player(game, ctx, self.player), val(game, ctx, self.n), ctx)
        return None


class Channel(Instr):
    def __init__(self, n=1, exhausted=False, player=None, out="channeled"):
        self.n, self.exhausted, self.player, self.out = n, exhausted, player, out

    def run(self, game, ctx):
        ctx.vars[self.out] = game.do_channel(_player(game, ctx, self.player), val(game, ctx, self.n), val(game, ctx, self.exhausted), ctx)
        return None


class Empower(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.do_empower(u, ctx)
        return None


class Disempower(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.do_disempower(u, ctx)
        return None


class Move(Instr):
    """Move units to `dest` (a location tuple, Ref, or 'base' meaning each unit's controller's base)."""

    def __init__(self, targets, dest, ready=False):
        self.targets, self.dest, self.ready = targets, dest, ready

    def run(self, game, ctx):
        us = _uids(game, ctx, self.targets)
        if not us:
            return None
        d = val(game, ctx, self.dest)
        if d is None:
            return None
        if d == "base":                      # each unit goes to its controller's base
            for u in us:
                game.do_move([u], ("base", game.objects[u].controller), ctx)
        else:
            game.do_move(us, d, ctx)
        if self.ready:
            for u in us:
                game.do_ready(u, ctx)
        return None


class Recall(Instr):
    def __init__(self, targets, exhausted=False):
        self.targets, self.exhausted = targets, exhausted

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.do_recall(u, ctx)
            if self.exhausted:
                game.do_exhaust(u, ctx)
        return None


class GainPoints(Instr):
    def __init__(self, n=1, player=None):
        self.n, self.player = n, player

    def run(self, game, ctx):
        game.gain_points(_player(game, ctx, self.player), val(game, ctx, self.n), "effect", ctx)
        return None


class LosePoints(Instr):
    def __init__(self, n=1, player=None):
        self.n, self.player = n, player

    def run(self, game, ctx):
        game.lose_points(_player(game, ctx, self.player), val(game, ctx, self.n), ctx)
        return None


class GainXP(Instr):
    def __init__(self, n=1, player=None):
        self.n, self.player = n, player

    def run(self, game, ctx):
        game.gain_xp(_player(game, ctx, self.player), val(game, ctx, self.n), ctx)
        return None


def _unit_play_locations(game, p):
    return [("base", p)] + [("bf", b.idx) for b in game.battlefields if b.controller == p]


class PlayToken(Instr):
    """Play a token. loc: 'here' | 'base' | Ref/location | None (controller chooses from valid locations)."""

    def __init__(self, token, loc="base", ready=False, count=1, exhausted=False, grant=None, out="token", player=None):
        self.token, self.loc, self.ready, self.count, self.exhausted, self.grant, self.out = token, loc, ready, count, exhausted, grant, out
        self.player = player        # "They play a ... token" (Walking Roost): that player plays and controls it (CR 182)

    def _p(self, game, ctx):
        return ctx.controller if self.player is None else _player(game, ctx, self.player)

    def run(self, game, ctx):
        loc = self.loc
        if loc == "choose" and ctx.target_bf is not None and game.db.tokens[self.token].is_unit:
            loc = ctx.target_bf      # CR 811.1.d.5: a hidden spell's unit is played at the battlefield it was hidden at
        if loc == "choose":
            # no location given: the usual valid locations for playing a unit, base or a battlefield you control (CR 355.2.a)
            locs = _unit_play_locations(game, self._p(game, ctx))
            if len(locs) > 1:
                return Decision(self._p(game, ctx), "choose_location", locs, out="__tokloc",
                                labels=[game.loc_name(l) for l in locs], info={"label": f"Play the {self.token} token where?"})
            loc = locs[0]
        return self._make(game, ctx, loc)

    _ACC = "__tok_accel"
    _ACC_PURPOSE = {"kind": "play", "types": {"unit"}, "uid": None}

    def resume(self, game, ctx, choice):
        st = ctx.vars.get(self._ACC)
        if st is not None:                       # the Accelerate payment for the next token (Rek'Sai, Breacher)
            ready = choice != "decline"
            if ready:
                game.apply_payment(self._p(game, ctx), choice, ctx, dict(self._ACC_PURPOSE))
            self._one(game, ctx, st, ready)
            return self._loop(game, ctx, st)
        return self._make(game, ctx, choice)

    def _accelerate(self, game, ctx):
        """Rek'Sai, Breacher: "Friendly units played from anywhere other than a player's hand have [Accelerate]."
        A token is played (CR 185.2.a, 350.2) from the chain it is created on (440.2.c), never from a hand, so a
        unit token gets the optional [1][C] cost (CR 805.1.b; tokens have no domain, 185.3.b: any Power)."""
        d = game.db.tokens[self.token]
        if not d.is_unit:
            return False
        # Firelights' Hideout: "the next unit you play this turn has [Accelerate]": a token unit is that unit too
        p = self._p(game, ctx)
        granted = bool(game.consume_turn_effects("grant_accelerate", player=p))
        if self.ready:
            return False
        return bool(granted or d.keywords.get("accelerate")
                    or game.rules("accelerate_if_not_from_hand", player=p))

    def _make(self, game, ctx, loc):
        if loc == "here":
            loc = ctx.here
        elif loc == "base":
            loc = ("base", self._p(game, ctx))
        elif not (isinstance(loc, tuple) and len(loc) == 2 and isinstance(loc[0], str)):
            loc = val(game, ctx, loc)
        if loc is None:
            return None
        st = {"loc": loc, "left": val(game, ctx, self.count), "made": []}
        if game.db.tokens[self.token].is_unit:
            ctx.vars[self._ACC] = st
            return self._loop(game, ctx, st)
        for _ in range(st["left"]):
            self._one(game, ctx, st, self.ready)
        return self._done(ctx, st)

    def _loop(self, game, ctx, st):
        while st["left"] > 0:
            if not self._accelerate(game, ctx):
                self._one(game, ctx, st, self.ready)
                continue
            from .payment import own_power
            d = game.db.tokens[self.token]
            pw = [own_power(list(d.domains)) if d.domains else "any"]
            r = _pay_decision(game, ctx, 1, pw, dict(self._ACC_PURPOSE), decline=True, label="Accelerate [1][C]",
                              player=self._p(game, ctx))
            if r == "cannot":
                self._one(game, ctx, st, False)
            elif r is None:
                self._one(game, ctx, st, True)
            else:
                r.info["accelerate_token"] = self.token
                return r
        ctx.vars.pop(self._ACC, None)
        return self._done(ctx, st)

    def _one(self, game, ctx, st, ready):
        st["left"] -= 1
        u = game.play_token(self._p(game, ctx), self.token, st["loc"], ready=ready, exhausted_gear=self.exhausted, ctx=ctx)
        if u is not None:
            st["made"].append(u)
            for kw, v in (self.grant or {}).items():
                game.add_mod(u, "keyword", (kw, v), duration="permanent", source=ctx.source)

    def _done(self, ctx, st):
        made = st["made"]
        ctx.vars[self.out] = made[-1] if made else None
        ctx.vars[self.out + "s"] = tuple(made)
        return None


class PlayCard(Instr):
    """Play a card (uid in Ref) from a non-hand zone as a limited action.
    ignore: 'all' | 'energy' | 'power' | None ; alt_cost: (energy, power_list) ; loc override."""

    def __init__(self, card, ignore=None, alt_cost=None, loc=None, may=True, out="played", player=None):
        self.card, self.ignore, self.alt_cost, self.loc, self.may, self.out, self.player = card, ignore, alt_cost, loc, may, out, player

    def run(self, game, ctx):
        u = val(game, ctx, self.card)
        if u is None or u not in game.objects:
            ctx.vars[self.out] = None
            return None
        loc = val(game, ctx, self.loc) if self.loc is not None else None
        d = game.objects[u].base_defn()
        if loc is None and d.is_unit and ctx.target_bf is None:
            pl, z = _player(game, ctx, self.player), game.objects[u].zone
            # CR 355.2: the usual locations plus the card's own permissions (open battlefield, ...), minus Rockfall Path
            locs = game._play_locations(pl, u, z) if z != "facedown" else _unit_play_locations(game, pl)
            if len(locs) > 1:
                return Decision(_player(game, ctx, self.player), "choose_location", locs, out="__playloc",
                                labels=[game.loc_name(l) for l in locs], info={"label": f"Play {d.name} where?"})
        return self._play(game, ctx, u, loc)

    def resume(self, game, ctx, choice):
        return self._play(game, ctx, val(game, ctx, self.card), choice)

    def _play(self, game, ctx, u, loc):
        alt = self.alt_cost(game, ctx) if callable(self.alt_cost) else self.alt_cost
        ok = game.limited_play(_player(game, ctx, self.player), u, ctx, ignore=self.ignore, alt_cost=alt, loc=loc)
        ctx.vars[self.out] = u if ok else None
        return None


class Add(Instr):
    """Add resources: energy int, power list of domains ('any' for [A])."""

    def __init__(self, energy=0, power=(), restriction=None):
        self.energy, self.power, self.restriction = energy, power, restriction

    def run(self, game, ctx):
        energy = val(game, ctx, self.energy)
        src = game.objects.get(ctx.source) if ctx.source is not None else None
        if src is not None and src.defn.is_token and src.defn.name == "Gold":
            # Renata Glasc: "your Gold [Add] an additional [1]" while within 3 points of the Victory Score
            energy += sum(int(v) for _, v in game.rules("gold_adds_extra", player=ctx.controller))
        game.add_resources(ctx.controller, energy, [val(game, ctx, p) for p in self.power], restriction=self.restriction)
        return None


class CounterItem(Instr):
    def __init__(self, target):
        self.target = target

    def run(self, game, ctx):
        t = val(game, ctx, self.target)
        if t is not None:
            game.do_counter(t, ctx)
        return None


class GainControlItem(Instr):
    """"Gain control of <a chain item>" (Mystic Reversal, Rebuttal); new_choices: "You may make new choices for it."
    (CR 750-755, Game.gain_control_of_item)."""

    def __init__(self, target, new_choices=False):
        self.target, self.new_choices = target, new_choices

    def run(self, game, ctx):
        t = val(game, ctx, self.target)
        if t is not None:
            game.gain_control_of_item(t, ctx.controller, new_choices=self.new_choices)
        return None


class Attach(Instr):
    def __init__(self, gear, unit):
        self.gear, self.unit = gear, unit

    def run(self, game, ctx):
        g, u = val(game, ctx, self.gear), val(game, ctx, self.unit)
        if g is not None and u is not None:
            game.do_attach(g, u, ctx)
        return None


class Detach(Instr):
    def __init__(self, gear):
        self.gear = gear

    def run(self, game, ctx):
        for g in _uids(game, ctx, self.gear):
            game.do_detach(g, ctx)
        return None


class GiveMight(Instr):
    """Give +/-N might for a duration ('turn' | 'combat' | 'permanent'). min_value snapshots (CR 479.4.b)."""

    def __init__(self, targets, amount, duration="turn", min_value=None):
        self.targets, self.amount, self.duration, self.min_value = targets, amount, duration, min_value

    def run(self, game, ctx):
        amt = val(game, ctx, self.amount)
        if amt is None:
            return None
        for u in _uids(game, ctx, self.targets):
            a = amt
            if self.min_value is not None and a < 0:
                cur = game.chars(u).might or 0
                a = -min(-a, max(cur - self.min_value, 0))
            game.give_might(u, a, duration=self.duration, ctx=ctx)
        return None


class SetMight(Instr):
    """Increase/set might to a value this turn (arithmetic layer, snapshotted)."""

    def __init__(self, targets, value, duration="turn", base=False):
        self.targets, self.value, self.duration, self.base = targets, value, duration, base

    def run(self, game, ctx):
        v = val(game, ctx, self.value)
        for u in _uids(game, ctx, self.targets):
            if self.base:
                game.add_mod(u, "base_might", v, duration=self.duration, source=ctx.source)
            else:
                cur = game.chars(u).actual_might or 0      # CR 143.2.c.1: from the actual (maybe negative) Might
                if v > cur:
                    game.add_mod(u, "might", v - cur, duration=self.duration, source=ctx.source)
        return None


class DoubleMight(Instr):
    def __init__(self, targets, duration="turn"):
        self.targets, self.duration = targets, duration

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            cur = game.chars(u).might or 0
            if cur > 0:
                game.add_mod(u, "might", cur, duration=self.duration, source=ctx.source)
        return None


class GiveKeyword(Instr):
    def __init__(self, targets, keyword, value=True, duration="turn"):
        self.targets, self.keyword, self.value, self.duration = targets, keyword, value, duration

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.add_mod(u, "keyword", (self.keyword, val(game, ctx, self.value)), duration=self.duration, source=ctx.source)
        return None


class GiveAbility(Instr):
    def __init__(self, targets, ability, duration="turn"):
        self.targets, self.ability, self.duration = targets, ability, duration

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.add_mod(u, "ability", self.ability, duration=self.duration, source=ctx.source)
        return None


class GiveTag(Instr):
    def __init__(self, targets, tag, duration="turn"):
        self.targets, self.tag, self.duration = targets, tag, duration

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.add_mod(u, "tag", self.tag, duration=self.duration, source=ctx.source)
        return None


class Prevent(Instr):
    def __init__(self, targets, amount, duration="turn"):
        self.targets, self.amount, self.duration = targets, amount, duration

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.add_mod(u, "prevent", val(game, ctx, self.amount), duration=self.duration, source=ctx.source)
        return None


class Delayed(Instr):
    """Register a delayed trigger: when `event` matching `filt` happens before `expires`, run `effect`."""

    def __init__(self, event, effect, filt=None, expires="turn", once=True, player=None, label=""):
        self.event, self.effect, self.filt, self.expires, self.once, self.player, self.label = event, effect, filt, expires, once, player, label

    def run(self, game, ctx):
        game.add_delayed(ctx, self.event, self.effect, self.filt, self.expires, self.once, self.label)
        return None


class DelayedPassive(Instr):
    """Register a turn-scoped passive effect (e.g. 'the next spell you play this turn deals 1 bonus damage')."""

    def __init__(self, kind, data, expires="turn", uses=None):
        self.kind, self.data, self.expires, self.uses = kind, data, expires, uses

    def run(self, game, ctx):
        game.add_turn_effect(ctx, self.kind, {k: val(game, ctx, v) if not callable(v) else v for k, v in self.data.items()}, self.expires, self.uses)
        return None


class Reflexive(Instr):
    """'Do this:' -> put a new chain item (effect) on the chain, controlled by ctx.controller."""

    def __init__(self, effect, times=1, label="do this"):
        self.effect, self.times, self.label = effect, times, label

    def run(self, game, ctx):
        for _ in range(val(game, ctx, self.times)):
            game.add_reflexive(ctx, self.effect, self.label)
        return None


def _pay_decision(game, ctx, e, pw, purpose, decline=True, label="", player=None, variants=None):
    """Offer every distinct way to pay (CR 445.2: paying Energy/Power is always optional; declining negates
    the instruction). Returns a Decision, or applies the only possibility and returns None. `variants`: other
    costs the payer may pick instead (Ezreal, Prodigy's "[1] or [A] less"); their plans are offered too."""
    from .payment import plan_label
    p = ctx.controller if player is None else player
    plans = []
    for ve, vp in variants or [(e, pw)]:
        if game.can_pay(p, ve, vp, purpose=purpose):
            plans += [pl for pl in game.payment_plans(p, ve, vp, purpose) if pl not in plans]
    opts = list(plans) + (["decline"] if decline else [])
    if not plans:
        return "cannot"
    if len(opts) == 1:
        game.apply_payment(p, plans[0], ctx, purpose)
        return None
    labels = [plan_label(game, pl) for pl in plans] + (["don't pay" + (f" ({label})" if label else "")] if decline else [])
    return Decision(p, "pay", opts, labels=labels, info={"energy": e, "power": list(pw), "for": label})


class PayResources(Instr):
    """'You may pay X' / 'pay X' (not a cost of playing). Stores True in out if paid. energy int, power list of domains.
    CR 445.2: a player instructed to pay Energy or Power may always decline, which negates the instruction."""

    def __init__(self, energy=0, power=(), out="paid", optional=True, player=None):
        self.energy, self.power, self.out, self.optional, self.player = energy, power, out, optional, player

    def _payer(self, game, ctx):
        return ctx.controller if self.player is None else _player(game, ctx, self.player)

    def run(self, game, ctx):
        e = val(game, ctx, self.energy)
        pw = [val(game, ctx, p) for p in self.power]
        payer = self._payer(game, ctx)
        variants = None
        if ctx.vars.get("__optional_cost"):        # an optional additional cost (Ezreal, Prodigy reduces those)
            variants = game.optional_cost_variants(payer, e, pw)
            e, pw = variants[0]
        purpose = {"kind": "effect", "uid": ctx.source}
        r = _pay_decision(game, ctx, e, pw, purpose, decline=True, label=f"{e} energy {pw}" if pw else f"{e} energy",
                          player=payer, variants=variants)
        if r == "cannot":
            ctx.vars[self.out] = False
            return None
        if r is None:
            ctx.vars[self.out] = True
            return None
        return r

    def resume(self, game, ctx, choice):
        if choice == "decline":
            ctx.vars[self.out] = False
        else:
            game.apply_payment(self._payer(game, ctx), choice, ctx, {"kind": "effect", "uid": ctx.source})
            ctx.vars[self.out] = True
        return None


class PayAnyEnergy(Instr):
    """'Pay any amount of energy' -> chooses amount into out, then how to pay it."""

    def __init__(self, out="x", power=False):
        self.out, self.power = out, power

    def _cost(self, n):
        return (0, ["any"] * n) if self.power else (n, [])

    def run(self, game, ctx):
        purpose = {"kind": "effect", "uid": ctx.source}
        opts = [n for n in range(0, 40) if game.can_pay(ctx.controller, *self._cost(n), purpose=purpose)]
        ctx.vars.pop("__payany", None)
        if len(opts) == 1:
            ctx.vars[self.out] = 0
            return None
        return Decision(ctx.controller, "pay_amount", opts, out=self.out, labels=[str(o) for o in opts])

    def resume(self, game, ctx, choice):
        purpose = {"kind": "effect", "uid": ctx.source}
        if "__payany" in ctx.vars:              # second step: how to pay the chosen amount
            n = ctx.vars.pop("__payany")
            ctx.vars[self.out] = n
            game.apply_payment(ctx.controller, choice, ctx, purpose)
            return None
        if not choice:
            return None
        r = _pay_decision(game, ctx, *self._cost(choice), purpose, decline=False)
        if isinstance(r, Decision):
            ctx.vars["__payany"] = choice
            r.out = None
            return r
        return None


class PayEquip(Instr):
    """Weaponmaster (CR 821.1.c): pay the chosen Equipment's Equip cost reduced by [A] -> out True if paid."""

    def __init__(self, gear, out="__eq"):
        self.gear, self.out = gear, out

    def _cost(self, game, ctx):
        from .abilities import Activated
        gear = val(game, ctx, self.gear)
        if gear is None or gear not in game.objects:
            return None
        # CR 821.1.c: the Equip ability is read even while the gear is attached and its printed text is inactive
        abl = list(game.abilities(gear))
        abl += [a for a in game.objects[gear].base_defn().abilities if a not in abl]
        for ab in abl:
            if isinstance(ab, Activated) and ab.is_equip and ab.cost.get("exhaust_unit") is None:
                d = game.objects[gear].base_defn()
                from .payment import own_power
                pw = [own_power(d.domains) if x == "C" else x for x in ab.cost.get("power", ())]
                if pw:
                    pw = pw[1:]      # "reduced by [A]": one Power symbol of any domain is waived (CR 821.1.c.3)
                e = ab.cost.get("energy", 0)
                f = ab.cost.get("energy_reduction_by_unit")     # Hextech Gauntlets: the unit it attaches to
                if f is not None and ctx.source in game.objects:
                    e = max(0, e - f(game, ctx.source))
                # the rest of the Equip cost is paid too ("[Order], Kill a friendly unit", "Spend 1 XP",
                # "[Chaos], Recycle 2 cards from your trash"): only Power is reduced (CR 821.1.c)
                ctx.vars["__eqx"] = {k: ab.cost[k] for k in ("sacrifice", "xp", "recycle") if ab.cost.get(k)}
                return e, pw
        return None

    def _extras_payable(self, game, ctx):
        x = ctx.vars.get("__eqx") or {}
        p = ctx.controller
        if x.get("xp", 0) > game.players[p].xp:
            return False
        if x.get("recycle", 0) > len([u for u, o in game.objects.items() if o.zone == "trash" and o.owner == p
                                      and not o.defn.is_token]):
            return False
        if x.get("sacrifice") is not None and not x["sacrifice"].candidates(game, ctx):
            return False
        return True

    def _paid(self, game, ctx):
        x = ctx.vars.get("__eqx") or {}
        if x.get("xp"):
            game.players[ctx.controller].xp -= x["xp"]
        ctx.vars[self.out] = True
        return None

    def run(self, game, ctx):
        c = self._cost(game, ctx)
        if c is None or not self._extras_payable(game, ctx):
            ctx.vars[self.out] = False
            return None
        purpose = {"kind": "ability", "types": {"gear"}, "uid": val(game, ctx, self.gear)}
        r = _pay_decision(game, ctx, c[0], c[1], purpose, decline=False)
        if r == "cannot":
            ctx.vars[self.out] = False
            return None
        if r is None:
            return self._paid(game, ctx)
        return r

    def resume(self, game, ctx, choice):
        purpose = {"kind": "ability", "types": {"gear"}, "uid": val(game, ctx, self.gear)}
        game.apply_payment(ctx.controller, choice, ctx, purpose)
        return self._paid(game, ctx)


class SpendXP(Instr):
    def __init__(self, n, out="paid", optional=True):
        self.n, self.out, self.optional = n, out, optional

    def run(self, game, ctx):
        n = val(game, ctx, self.n)
        p = game.players[ctx.controller]
        if p.xp < n:
            ctx.vars[self.out] = False
            return None
        if not self.optional:
            p.xp -= n; ctx.vars[self.out] = True
            return None
        return Decision(ctx.controller, "yesno", [True, False], out=self.out, labels=[f"spend {n} XP", "don't"])

    def resume(self, game, ctx, choice):
        if choice:
            game.players[ctx.controller].xp -= val(game, ctx, self.n)
        return None


def _nocturne_step(game, ctx, cards, viewer=None):
    """Nocturne, Horrifying (errata): "As you look at or reveal me from the top of your deck, you may banish me. If
    you do, you may play me for [A]." A replacement in a secret zone (CR 370.1.c.1): asked as the cards are seen.
    viewer: the player looking (Look: the effect's controller); None for a reveal, which each card's owner makes."""
    from .abilities import PlayPermission
    done = ctx.vars.setdefault("__noct_done", [])
    for u in cards:
        o = game.objects.get(u)
        if u in done or o is None or o.zone != "deck" or (viewer is not None and o.owner != viewer):
            continue
        if not any(isinstance(ab, PlayPermission) and ab.perm == "as_seen_from_deck" for ab in game._abilities_of(u, o)):
            continue
        done.append(u)
        ctx.vars["__noct"] = u
        nm = game.label(u)
        return Decision(o.owner, "seen_from_deck", ["keep", "banish_play", "banish"], out="__noct_ans",
                        labels=[f"leave {nm} in the deck", f"banish {nm} and play it for [A]", f"banish {nm}"],
                        info={"uid": u, "label": "As you look at or reveal me: you may banish me, then play me for [A]"})
    return None


def _nocturne_apply(game, ctx, choice):
    """Resolve a seen_from_deck answer, or the play location asked after it. Returns a Decision or None."""
    u = ctx.vars.get("__noct")
    if u is None:
        return None
    p = game.objects[u].owner
    if ctx.vars.pop("__noct_loc_wait", False):
        game.limited_play(p, u, ctx, alt_cost=(0, ["any"]), loc=choice)
        return None
    if choice == "keep":
        return None
    game.do_banish([u], ctx)
    if choice == "banish_play" and game.objects[u].zone == "banish":
        # CR 355.2.a: played like any unit, to its owner's base or a battlefield they control (not the effect's place)
        locs = game._play_locations(p, u, "banish")
        if len(locs) > 1:
            ctx.vars["__noct_loc_wait"] = True
            return Decision(p, "choose_location", locs, out="__noct_loc", labels=[game.loc_name(l) for l in locs],
                            info={"label": f"Play {game.label(u)} where?"})
        if locs:
            game.limited_play(p, u, ctx, alt_cost=(0, ["any"]), loc=locs[0])
    return None


class SeeFromDeck(Instr):
    """Cards just revealed from the top of their owners' decks (cards: Ref/callable -> uids): each owner may use
    Nocturne, Horrifying's replacement on them. Later steps must check the cards are still in the deck."""

    def __init__(self, cards):
        self.cards = cards

    def run(self, game, ctx):
        ctx.vars["__noct_done"] = []
        return _nocturne_step(game, ctx, [u for u in (val(game, ctx, self.cards) or ()) if u is not None])

    def resume(self, game, ctx, choice):
        d = _nocturne_apply(game, ctx, choice)
        if d is not None:
            return d
        return _nocturne_step(game, ctx, [u for u in (val(game, ctx, self.cards) or ()) if u is not None])


class Look(Instr):
    """Look at top n cards of your deck; stores list of uids in out (they stay in the deck)."""

    def __init__(self, n, out="looked", player=None, reveal=False):
        self.n, self.out, self.player, self.reveal = n, out, player, reveal

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        n = val(game, ctx, self.n)
        cards = game.players[p].deck[:n]
        ctx.vars[self.out] = list(cards)
        ctx.vars["__noct_done"] = []
        if self.reveal:
            game.emit("reveal", player=p, cards=list(cards), ctx=ctx)
        return _nocturne_step(game, ctx, cards, viewer=ctx.controller)

    def resume(self, game, ctx, choice):
        d = _nocturne_apply(game, ctx, choice)
        if d is not None:
            return d
        cards = ctx.vars.get(self.out) or []
        ctx.vars[self.out] = [u for u in cards if game.objects[u].zone == "deck"]
        return _nocturne_step(game, ctx, cards, viewer=ctx.controller)


class Mill(Instr):
    """Put the top n cards of a player's main deck into their trash."""

    def __init__(self, n=1, player=None):
        self.n, self.player = n, player

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        for _ in range(val(game, ctx, self.n)):
            ps = game.players[p]
            if not game._burn_out_until_cards(p):     # CR 432.1.b
                break
            game.put_in_trash(ps.deck[0], ctx)      # put_in_trash takes it out of the deck
        return None


class RevealTopRune(Instr):
    def __init__(self, out="rune", player=None):
        self.out, self.player = out, player

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        rd = game.players[p].rune_deck
        ctx.vars[self.out] = rd[0] if rd else None
        return None


class ToHand(Instr):
    """Put cards (uids) into their owner's hand from wherever they are."""

    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.put_in_hand(u, ctx)
        return None


class DrawCard(Instr):
    """Draw specific cards ("... and draw it"): the Draw action on a chosen card (CR 414.1), unlike ToHand."""

    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        batch = game.tick()
        for u in _uids(game, ctx, self.targets):
            game.draw_card(u, ctx, batch=batch)
        return None


class ToTrash(Instr):
    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.put_in_trash(u, ctx)
        return None


class ToTop(Instr):
    """Put cards back on top of their owner's deck in the given order."""

    def __init__(self, targets):
        self.targets = targets

    def run(self, game, ctx):
        for u in reversed(_uids(game, ctx, self.targets)):
            game.put_on_top(u)
        return None


class Predict(Instr):
    def __init__(self, n=1, player=None):
        self.n, self.player = n, player

    def run(self, game, ctx):
        p = _player(game, ctx, self.player)
        n = val(game, ctx, self.n)
        cards = game.players[p].deck[:n]
        if not cards:
            return None
        if "__pred_cards" not in ctx.vars:
            ctx.vars["__pred_cards"] = list(cards)
            ctx.vars["__noct_done"] = []
        d = _nocturne_step(game, ctx, ctx.vars["__pred_cards"], viewer=p)
        if d is not None:
            ctx.vars["__pred_wait"] = True
            return d
        cards = [u for u in ctx.vars.pop("__pred_cards") if game.objects[u].zone == "deck"]
        if not cards:
            return None
        opts = []
        for k in range(len(cards) + 1):
            opts += [tuple(c) for c in itertools.combinations(cards, k)]
        ctx.vars["__pred_list"] = list(cards)
        return Decision(p, "predict", opts, out="__predict", labels=["recycle: " + (", ".join(game.label(u) for u in o) or "nothing") for o in opts])

    def resume(self, game, ctx, choice):
        if ctx.vars.pop("__pred_wait", False):
            d = _nocturne_apply(game, ctx, choice)
            if d is not None:
                ctx.vars["__pred_wait"] = True
                return d
            return self.run(game, ctx)
        p = _player(game, ctx, self.player)
        deck = game.players[p].deck
        if ctx.vars.pop("__pred_ordering", False):
            # CR 437.1.a: the rest go back on top "in any order": choice is the new top-down order
            ctx.vars.pop("__pred_list", None)
            order = [u for u in (choice or ()) if u in deck]
            if order:
                rest = [u for u in deck if u not in order]
                deck[:] = order + rest
                game.bump()
            return None
        if choice:
            game.do_recycle(list(choice), ctx)
        kept = [u for u in ctx.vars.get("__pred_list", ()) if u in deck and u not in (choice or ())]
        if len(kept) < 2:
            ctx.vars.pop("__pred_list", None)
            return None
        perms = list(itertools.permutations(kept))
        ctx.vars["__pred_ordering"] = True
        return Decision(p, "predict_order", perms, out="__predict_order",
                        labels=["top to bottom: " + ", ".join(game.label(u) for u in o) for o in perms])


class TakeControl(Instr):
    def __init__(self, targets, duration="permanent"):
        self.targets, self.duration = targets, duration

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.take_control(u, ctx.controller, ctx, duration=self.duration)
        return None


class Hide(Instr):
    """Hide a card (uid) facedown at a battlefield you control."""

    def __init__(self, card, loc):
        self.card, self.loc = card, loc

    def run(self, game, ctx):
        u, loc = val(game, ctx, self.card), val(game, ctx, self.loc)
        if u is not None and loc is not None:
            game.do_hide(ctx.controller, u, loc, ctx)
        return None


class Emit(Instr):
    def __init__(self, kind, **data):
        self.kind, self.data = kind, data

    def run(self, game, ctx):
        game.emit(self.kind, **{k: val(game, ctx, v) for k, v in self.data.items()}, ctx=ctx)
        return None


class ActivateTriggers(Instr):
    """'Activate the conquer effects of units here' etc."""

    def __init__(self, targets, event):
        self.targets, self.event = targets, event

    def run(self, game, ctx):
        for u in _uids(game, ctx, self.targets):
            game.activate_named_triggers(u, self.event, ctx)
        return None


class ReplaceWithToken(Instr):
    def __init__(self, target, token):
        self.target, self.token = target, token

    def run(self, game, ctx):
        t = val(game, ctx, self.target)
        if t is not None:
            game.replace_with_token(t, self.token, ctx)
        return None


class ExtraTurn(Instr):
    def __init__(self, player=None):
        self.player = player

    def run(self, game, ctx):
        game.turn_queue.insert(0, _player(game, ctx, self.player))
        return None


class SwapLocations(Instr):
    def __init__(self, a, b):
        self.a, self.b = a, b

    def run(self, game, ctx):
        # CR 124: "me"/"it" are the objects as they were when the ability triggered or chose them; one that left the
        # board and came back is a new object (Tideturner returned and replayed with its play trigger on the chain).
        ua, ub = _uids(game, ctx, self.a), _uids(game, ctx, self.b)
        if not ua or not ub:
            return None
        a, b = ua[0], ub[0]
        la, lb = game.objects[a].location, game.objects[b].location
        if la is None or lb is None or la == lb:
            return None
        game.do_move([a], lb, ctx)
        game.do_move([b], la, ctx)
        return None


class CopyAs(Instr):
    def __init__(self, target, model):
        self.target, self.model = target, model

    def run(self, game, ctx):
        t, m = val(game, ctx, self.target), val(game, ctx, self.model)
        if t is not None and m is not None:
            game.objects[t].copy_of = game.objects[m].base_defn()      # copiable values (CR 712)
            game.objects[t].chars_cache = None
            game.restruct()
        return None


# ------------------------------------------------------------------ common value helpers
def count(sel):
    return lambda g, c: len(sel.candidates(g, c))


def might_of(ref):
    def f(g, c):
        u = val(g, c, ref)
        return (g.chars(u).might if u in g.objects else None)
    return f


def controller_of(ref):
    """The object's controller; once it has left the board, its controller as it last existed there (Hidden Blade:
    "Kill a unit at a battlefield. Its controller draws 2." - a unit you took control of makes you draw)."""
    def f(g, c):
        o = g.objects.get(val(g, c, ref))
        if o is None:
            return None
        if o.zone not in ("board", "chain") and "__lk_controller" in o.temp:
            return o.temp["__lk_controller"]
        return o.controller
    return f


def owner_of(ref):
    return lambda g, c: g.objects[val(g, c, ref)].owner if val(g, c, ref) in g.objects else None


def loc_of(ref):
    return lambda g, c: g.objects[val(g, c, ref)].place if val(g, c, ref) in g.objects else None


def opponent(g, c):
    return g.opponent(c.controller)


def hand_size(player=None):
    return lambda g, c: len(g.players[c.controller if player is None else val(g, c, player)].hand)


def is_my_turn(g, c):
    return g.turn_player == c.controller


def has_var(name):
    return lambda g, c: c.vars.get(name) not in (None, False, (), [])


def not_(f):
    return lambda g, c: not val(g, c, f)


def all_of(*fs):
    return lambda g, c: all(val(g, c, f) for f in fs)


def any_of(*fs):
    return lambda g, c: any(val(g, c, f) for f in fs)


def legion(g, c):
    return g.legion_active(c.controller, c.source)


def played_cost_additional(name="add"):
    return lambda g, c: bool(c.paid.get(name))


__all__ = [n for n in dir() if not n.startswith("_")]
