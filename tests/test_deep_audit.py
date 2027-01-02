"""Deep rules audit 2026-11-06 20:19: niche interactions from the Kai'Sa and Riven lists (Brynhir Thundersong with a
hidden Temporal Breach, Baron Nashor with The Exile, Astral Heron after it dies, Thrill of the Hunt dodging a spell)
and plays made by effects (CR 420.3.b: every normal step of playing applies, including "can't play" locks)."""
import pathlib

import pytest

from riftsim.core.cards import CardDB
from riftsim.core.deck import Deck
from riftsim.core.scripts import script_all
from riftsim.core.vm import Context
from test_champions import put, settle
from test_targeting import give, main_phase

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def db():
    return script_all(CardDB.load(str(ROOT / "data/cards/riftbound.json")))


def _deck(db, name):
    return Deck.load(str(ROOT / f"data/decks/preban/{name}.json"), db)


def _ready_runes(g, p):
    for u in g.players[p].runes:
        g.objects[u].exhausted = False
    g.pending = None
    g.restruct()


def _drive(g, pick=None, stop=None, limit=60):
    """Run decisions: pick(d) may return a choice; stop(d) ends the loop. Defaults pass / first option."""
    for _ in range(limit):
        d = g.run()
        if d is None:
            return None
        if stop is not None and stop(d):
            return d
        c = pick(d) if pick is not None else None
        if c == "rerun":                 # pick changed the game: ask for a fresh decision
            continue
        if c is not None:
            g.choose(c)
            continue
        if d.kind == "action" and not g.chain and g.showdown is None and g.combat is None:
            return d
        g.choose(("pass",) if ("pass",) in d.options else d.options[0])
    raise AssertionError("did not settle")


def _rockfall(g, db, idx):
    g.objects[g.battlefields[idx].uid].defn = next(c for c in db if c.name == "Rockfall Path")
    g.restruct()


def test_hidden_temporal_breach_on_brynhir_locks_the_opponent_on_their_turn(db):
    # Kai'Sa walks Brynhir to a battlefield, hides Temporal Breach there and flips it on the opponent's turn: Brynhir is
    # played again, so "When you play me, opponents can't play cards this turn" locks the opponent for their own turn.
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    bry = put(g, db, 0, "Brynhir Thundersong", ("bf", 0))
    g.set_bf_controller(0, 0)
    tb = give(g, 0, "Temporal Breach", db)
    assert g.do_hide(0, tb, ("bf", 0))
    g.objects[tb].facedown_turn = g.turn - 1
    g.restruct()
    settle(g)
    g.choose(("end_turn",))
    _drive(g, stop=lambda d: g.turn_player == 1 and g.phase == "main" and d.kind == "action" and not g.chain)
    _ready_runes(g, 1)
    herder = put(g, db, 1, "Stellacorn Herder", ("base", 1))
    sp = give(g, 1, "Discipline", db)
    assert any(o[0] == "play" for o in g.legal_actions(1))
    g.run()
    g.choose(("play", sp))
    flipped = []

    def pick(d):
        if d.kind in ("choose", "choose_many"):
            return bry if bry in d.options else (herder if herder in d.options else None)
        if d.kind == "action" and d.player == 0 and not flipped and ("play", tb) in d.options:
            flipped.append(1)
            return ("play", tb)
        return None
    _drive(g, pick=pick)
    assert flipped and g.objects[tb].zone == "trash"
    assert g.objects[bry].zone == "board" and g.objects[bry].location == ("bf", 0)
    assert any(t["kind"] == "cant_play" and 1 in t["data"]["players"] for t in g.turn_effects)
    assert not [o for o in g.legal_actions(1) if o[0] == "play"]


def test_temporal_breach_on_a_locked_opponents_unit_leaves_it_banished(db):
    # CR 420.3.b: "its owner plays it" is a normal play, so Brynhir's lock stops it; the unit stays banished (420.3.c)
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    foe = put(g, db, 1, "Stellacorn Herder", ("bf", 1))
    g.add_turn_effect(Context(0, None), "cant_play", {"players": [1]})
    tb = give(g, 0, "Temporal Breach", db)
    _ready_runes(g, 0)
    g.run()
    g.choose(("play", tb))
    _drive(g, pick=lambda d: foe if d.kind in ("choose", "choose_many") and foe in d.options else None)
    assert g.objects[foe].zone == "banish"


def test_baron_nashor_played_to_a_controlled_battlefield_enters_the_pit_ready_with_the_exile(db):
    # The Exile: "Units you play to battlefields you control enter ready." Baron's "I enter there" moves the entry to the
    # new Baron Pit; his controller orders the two replacements (CR 372.1), so he arrives at the Pit ready.
    for where, ready in ((("bf", 0), True), (("base", 0), False)):
        g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "kaisa_void")])
        g.do_channel(0, 4)
        _ready_runes(g, 0)
        put(g, db, 0, "Stellacorn Herder", ("bf", 0))
        g.set_bf_controller(0, 0)
        baron = give(g, 0, "Baron Nashor", db)
        g.pending = None
        g.run()
        g.choose(("play", baron, where))
        _drive(g)
        pit = g.battlefields[-1]
        assert g.objects[pit.uid].defn.name == "Baron Pit"
        assert g.objects[baron].location == ("bf", pit.idx)
        assert g.objects[baron].exhausted == (not ready), where


def test_astral_heron_discount_stays_when_heron_dies_with_its_trigger_on_the_chain(db):
    # CR 383.2.a example: "if I'm at a battlefield" is part of the condition; removed in reaction, the ability still resolves
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "kaisa_void")])
    h = put(g, db, 0, "Astral Heron", ("bf", 0))
    s = give(g, 0, "Discipline", db)
    a = put(g, db, 0, "Stellacorn Herder", ("base", 0), exclude=(h,))
    g.players[0].played_this_turn = []
    g.pending = None
    g.run()
    g.choose(("play", s))
    killed = []

    def pick(d):
        if not killed and any(it.kind == "trigger" and it.uid == h for it in g.chain):
            g.do_kill([h], None)
            killed.append(1)
            g.pending, g.dirty = None, True
            return "rerun"
        if d.kind in ("choose", "choose_many") and a in d.options:
            return a
        return None
    _drive(g, pick=pick)
    assert killed and g.objects[h].zone == "trash"
    blitz = give(g, 0, "Blitzcrank, Impassive", db)          # 5 [C]: next card costs [2][A][A] less -> 3, no power
    assert g.card_cost(0, blitz, "hand", ("base", 0)) == (3, [])


def test_thrill_of_the_hunt_dodges_a_spell_and_skips_rockfall_path(db):
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "kaisa_void")])
    g.do_channel(1, 4)
    _ready_runes(g, 1)
    _rockfall(g, db, 0)
    if len(g.battlefields) < 3:
        g.add_battlefield_token(1, "Baron Pit", None)
    r = put(g, db, 1, "Rengar, Pouncing", ("bf", 1))
    g.set_bf_controller(1, 1)
    ray = give(g, 0, "Hextech Ray", db)
    th = give(g, 1, "Thrill of the Hunt", db)
    g.pending = None
    g.run()
    g.choose(("play", ray))
    seen = {}

    def pick(d):
        if d.kind == "choose_location" and d.player == 1:
            seen["locs"] = list(d.options)
            return d.options[-1]
        if d.kind in ("choose", "choose_many") and r in d.options:
            return r
        if d.kind == "action" and d.player == 1 and "th" not in seen and ("play", th) in d.options:
            seen["th"] = 1
            return ("play", th)
        return None
    _drive(g, pick=pick)
    assert "th" in seen and g.objects[r].zone == "board" and g.objects[r].damage == 0
    assert ("bf", 0) not in seen.get("locs", [g.objects[r].location])       # Rockfall Path: units can't be played here
    assert g.objects[r].location != ("bf", 0)


def test_rockfall_path_stops_unit_tokens_and_hidden_units(db):
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    _rockfall(g, db, 0)
    assert g.play_token(0, "Recruit", ("bf", 0), ctx=Context(0, None)) is None     # tokens are played too (CR 185.2.a)
    assert g.play_token(0, "Recruit", ("bf", 1), ctx=Context(0, None)) is not None
    fae = give(g, 0, "Mischievous Marai", db)
    g.set_bf_controller(0, 0)
    assert g.do_hide(0, fae, ("bf", 0))
    g.objects[fae].facedown_turn = g.turn - 1
    g.restruct()
    assert g._play_locations(0, fae, "facedown") == []


def test_big_combat_damage_is_assigned_one_unit_at_a_time_and_every_option_completes(db):
    # Self-play hung for 15+ minutes listing every split of a big excess over many units. The same legal set is now
    # offered one unit at a time once there are more than ASSIGN_FLAT_LIMIT assignments.
    from riftsim.core.flow import DamageAssignments
    big = DamageAssignments([(2, 1)] * 10, 60)
    assert big.count() > 10 ** 9 and big.amounts(()) == list(range(2, 43))
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    foes = [put(g, db, 1, "Stellacorn Herder", ("bf", 0), exclude=()) for _ in range(1)]
    for _ in range(4):
        foes.append(put(g, db, 1, "Stellacorn Herder", ("bf", 0), exclude=tuple(foes)))
    g.combat = {"bf": 0, "attacker": 0, "defender": 1, "step": "damage", "assign": {}}
    g._task_assign(0, tuple(foes), 40)
    dp = g._assign_dp(foes, 40, 0)
    assert dp.count() > g.ASSIGN_FLAT_LIMIT
    rnd = __import__("random").Random(3)
    steps = 0
    while 0 not in g.combat["assign"]:
        if g.tasks and g.tasks[-1][0] == "assign_step":
            g._task(*g.tasks.pop())
            continue
        d = g.pending
        assert d is not None and d.kind == "assign_damage_step"
        assert all(dp.count(d.info["prefix"] + (a,)) for a in d.options)
        g.choose(rnd.choice(d.options))
        steps += 1
    plan = g.combat["assign"][0]
    assert steps >= 1 and sum(plan) == 40 and plan in set(dp.plans())


# ----------------------------------------------------------------------------- 2026-11-07 00:20 run: errata wording
def _resolve(g, pick=None):
    return _drive(g, pick=lambda d: (True if d.kind == "yesno" else None) if pick is None else pick(d))


def test_guards_pays_order_to_ready_the_sand_soldier_it_made(db):
    # Guards! (errata): "Play a 2 [M] Sand Soldier unit token. Then do this: You may pay [C] to ready it." The
    # auto-scripter read "it" as a chosen unit, so paying readied nothing.
    g = main_phase(db, [_deck(db, "azir_emperor"), _deck(db, "kaisa_void")])
    gu = give(g, 0, "Guards!", db)
    g.pending = None
    g.run()
    g.choose(("play", gu))
    _resolve(g, pick=lambda d: True if d.kind == "yesno" else (d.options[0] if d.kind == "pay" else None))
    soldiers = [u for u, o in g.objects.items() if o.defn.name == "Sand Soldier" and o.zone == "board"]
    assert len(soldiers) == 1 and not g.objects[soldiers[0]].exhausted


def test_tideturner_only_swaps_with_a_unit_at_another_location(db):
    # Tideturner (errata): "you may choose a unit you control at another location"
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "kaisa_void")])
    here = put(g, db, 0, "Stellacorn Herder", ("bf", 0))
    home = put(g, db, 0, "Stellacorn Herder", ("base", 0), exclude=(here,))
    g.set_bf_controller(0, 0)
    tt = give(g, 0, "Tideturner", db)
    ab = next(a for a in g.abilities(tt) if type(a).__name__ == "Triggered")
    ch = next(i for i in (ab.target_code or []) + ab.code if type(i).__name__ == "Choose")
    g.objects[tt].location = ("bf", 0)            # as if it had entered at the battlefield
    assert g.choice_candidates(Context(0, tt), ch.sel, targeted=True) == [home]
    g.objects[tt].location = None
    g.pending = None
    g.run()
    g.choose(("play", tt, ("bf", 0)))
    _resolve(g)
    assert g.objects[tt].location == ("base", 0) and g.objects[home].location == ("bf", 0)


def test_arise_readies_up_to_two_soldiers(db):
    """Arise! (errata): "... Then do this: Ready up to two of them." is a reflexive trigger (CR 388): it goes on the
    chain after the tokens are played, the tokens (public, so targets) are chosen as it is finalized, up to two of
    them, and players get priority before it resolves."""
    g = main_phase(db, [_deck(db, "azir_emperor"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    for name in ("B.F. Sword", "Doran's Shield", "Soul Sword"):
        put(g, db, 0, name, ("base", 0))
    ar = give(g, 0, "Arise!", db)
    for r in list(g.players[0].rune_deck)[:8]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ar))
    seen = {}

    def pick(d):
        if d.kind == "choose_many" and any(it.kind == "reflexive" for it in g.chain):
            refl = next(it for it in g.chain if it.kind == "reflexive")
            seen["finalized"] = refl.finalized
            seen["opts"] = d.options
            seen["tokens"] = tuple(refl.ctx.vars.get("__sss") or ())
            seen["spell_zone"] = g.objects[ar].zone
            return max(d.options, key=lambda o: len(o) if isinstance(o, tuple) else 0)
        return None
    _drive(g, pick=pick)
    toks = seen["tokens"]
    assert len(toks) == 3 and seen["finalized"] is False          # chosen while the reflexive item is finalized
    assert max(len(o) for o in seen["opts"] if isinstance(o, tuple)) == 2
    assert sum(1 for u in toks if not g.objects[u].exhausted) == 2


# ----------------------------------------------------------------------------- 2026-11-07 05:20 run: errata, other cards
def _card(db, name):
    return next(c for c in db if c.name == name)


def _choose_of(ab):
    return next(i for i in (ab.target_code or []) + list(ab.code) if type(i).__name__ in ("Choose", "ChooseFromList"))


def test_up_to_errata_dark_child_sona_janna(db):
    # Origins/Spiritforged errata: "ready up to 2 runes", "ready up to 4 friendly runes", "move up to one enemy unit"
    for name, n in (("Dark Child, Starter", 2), ("Sona, Harmonious", 4), ("Janna, Savior", 1)):
        ch = _choose_of(_card(db, name).abilities[-1])
        assert ch.n == n and ch.up_to, name
    sel = _choose_of(_card(db, "Dark Child, Starter").abilities[-1]).sel
    assert sel.side == "friendly"                      # it used to offer the opponent's runes too


def test_yone_conquer_trigger_exists_once(db):
    yone = _card(db, "Yone, Blademaster")
    assert sum(1 for a in yone.abilities if getattr(a, "event", None) == "conquer_self") == 1


def test_karma_buffs_on_cards_recycled_to_the_main_deck_not_runes(db):
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    k = put(g, db, 0, "Karma, Channeler", ("base", 0))
    g.pending = None
    settle(g)
    n = len(g.events)
    g.do_recycle([g.players[0].runes[0]], Context(0, None))           # rune -> rune deck: no trigger
    assert not [e for e in g.events[n:] if e["kind"] == "trigger" and e["source"] == k]
    card = g.players[0].hand[0]
    g.do_recycle([card], Context(0, None))                            # card -> Main Deck: buff
    assert [e for e in g.events[n:] if e["kind"] == "trigger" and e["source"] == k]


def test_elnuk_herd_may_pump_itself_and_recycles_only_itself_from_face_down(db):
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    other = put(g, db, 0, "Stellacorn Herder", ("bf", 0))
    g.set_bf_controller(0, 0)
    el = give(g, 0, "Elnuk Herd", db)
    assert g.do_hide(0, el, ("bf", 0))
    g.objects[el].facedown_turn = g.turn - 1
    g.pending = None
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == el))
    seen = []

    def pick(d):
        if d.kind in ("choose", "choose_many"):
            seen.append(set(d.options))
            return el if el in d.options else None
        return None
    _drive(g, pick=pick)
    assert seen and el in seen[0] and other in seen[0]          # errata: "a friendly unit" (itself included)
    assert g.objects[el].zone == "deck" and g.objects[other].zone == "board"


def test_portal_rescue_returns_a_borrowed_unit_to_its_owners_base(db):
    # errata: "Banish a friendly unit, then its owner plays it to their base"
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    stolen = put(g, db, 1, "Stellacorn Herder", ("bf", 0))
    g.objects[stolen].controller = 0
    g.restruct()
    pr = give(g, 0, "Portal Rescue", db)
    _ready_runes(g, 0)
    g.run()
    g.choose(("play", pr))
    _drive(g, pick=lambda d: stolen if d.kind in ("choose", "choose_many") and stolen in d.options else None)
    assert g.objects[stolen].zone == "board" and g.objects[stolen].location == ("base", 1)
    assert g.objects[stolen].controller == 1


# ----------------------------------------------------------------------------- 2026-11-07 10:20 run: Legion
def test_noxus_hopeful_costs_2_less_only_with_legion(db):
    # "[Legion] — I cost [2] less." The auto-scripter dropped the Legion condition, so Kai'Sa's three Hopefuls always
    # cost [2] instead of [4].
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    nh = give(g, 0, "Noxus Hopeful", db)
    g.players[0].played_this_turn = []
    g.restruct()
    assert g.card_cost(0, nh, "hand", ("base", 0)) == (4, [])
    other = give(g, 0, "Stupefy", db)
    g.players[0].played_this_turn = [other]
    g.restruct()
    assert g.card_cost(0, nh, "hand", ("base", 0)) == (2, [])


@pytest.mark.parametrize("name", ["Darius, Hand of Noxus", "Hand of Noxus", "Sun Disc"])
def test_legion_activated_abilities_need_legion(db, name):
    # "[T]: [Reaction], [Legion] — [Add] [1]." / "[T]: [Legion] — ...": usable only once you've played another card
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    u = put(g, db, 0, "Forecaster", ("base", 0))
    g.objects[u].defn = _card(db, name)
    g.restruct()
    idx = next(i for i, a in enumerate(g.abilities(u)) if type(a).__name__ == "Activated")
    ab = g.abilities(u)[idx]
    g.players[0].played_this_turn = []
    g.restruct()
    assert not g._can_activate(0, u, idx, ab)
    g.players[0].played_this_turn = [give(g, 0, "Stupefy", db)]
    g.restruct()
    assert g._can_activate(0, u, idx, ab)


# ----------------------------------------------------------------------------- 2026-11-07 15:20 run: [Level N]
def test_level_3_enter_ready_needs_level_3(db):
    # Bandle Soldier "[Level 3][>] I enter ready." and Scorchclaw "[Level 3][>] I have +1 [M] and enter ready."
    # The auto-scripter dropped the Level condition, so both always entered ready (and Scorchclaw always had +1).
    for name in ("Bandle Soldier", "Scorchclaw"):
        defn = _card(db, name)
        for xp, active in ((0, False), (2, False), (3, True)):
            g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
            g.players[0].xp = xp
            u = put(g, db, 0, "Forecaster", ("base", 0))
            g.objects[u].defn = defn
            g.restruct()
            flagged = [a for a in g.abilities(u) if "Level 3" in (a.source_text or "") + (a.label or "")]
            assert flagged, name
            assert all(a.active(g, u) == active for a in flagged), (name, xp)
        if name == "Scorchclaw":
            g.players[0].xp = 0
            g.restruct()
            base = g.chars(u).might
            g.players[0].xp = 3
            g.restruct()
            assert g.chars(u).might == base + 1


def test_every_flagged_line_carries_its_condition(db):
    # Every ability parsed from a [Legion] / [Empowered] / [Level N] line must be conditional.
    from riftsim.core.scripts.auto_grammar import script_line, split_lead_keywords
    missing = []
    for c in db:
        for line in (c.text or "").split("\n"):
            flags, body = split_lead_keywords(line)
            if not body or not any(f.split(" ")[0] in ("legion", "empowered", "level") for f in flags):
                continue
            try:
                abs_ = script_line(c, line)
            except Exception:
                continue
            missing += [(c.name, line) for a in abs_ if hasattr(a, "cond") and a.cond is None]
    assert not missing, missing[:10]


# ----------------------------------------------------------------------------- 2026-11-07 20:20 run: play locations
def _clear_bfs(g, db=None):
    for bf in g.battlefields if db is not None else ():
        g.objects[bf.uid].defn = _card(db, "Windswept Hillock")      # no "can't play here" battlefield in the way
    for u, o in g.objects.items():
        if o.zone == "board" and o.location is not None and o.location[0] == "bf":
            o.zone, o.location = "trash", None
    for bf in g.battlefields:
        bf.controller = None
    g.pending = None
    g.restruct()


def _locs(g, p, uid):
    return [l for l in g._play_locations(p, uid, g.objects[uid].zone) if l[0] == "bf"]


def test_play_location_permissions_follow_the_printed_text(db):
    # "You may play me to an open battlefield", "I can be played to a battlefield you're attacking" and "You may play
    # me to an occupied enemy battlefield" were all read as "any battlefield".
    g = main_phase(db, [_deck(db, "reksai_void_burrower"), _deck(db, "viktor_herald")])
    _clear_bfs(g, db)
    g.battlefields[1].controller = 1                         # bf 0 open, bf 1 enemy-controlled and empty
    scout, dog, rengar = (give(g, 0, n, db) for n in ("Sai Scout", "Deadbloom Predator", "Rengar, Pouncing"))
    g.restruct()
    assert _locs(g, 0, scout) == [("bf", 0)]                 # open = unoccupied and uncontrolled (CR 170.11.c)
    assert _locs(g, 0, dog) == [] and _locs(g, 0, rengar) == []
    enemy = put(g, db, 1, "Forecaster", ("bf", 1))
    put(g, db, 1, "Forecaster", ("bf", 0))                   # bf 0 occupied, so no longer open
    g.restruct()
    assert _locs(g, 0, scout) == []
    assert _locs(g, 0, dog) == [("bf", 1)]                   # occupied enemy battlefield only
    assert _locs(g, 0, rengar) == []
    g.combat = {"bf": 1, "attacker": 0, "defender": 1, "step": "showdown"}
    g.restruct()
    assert _locs(g, 0, rengar) == [("bf", 1)]                # the battlefield you're attacking
    g.combat = {"bf": 1, "attacker": 1, "defender": 0, "step": "showdown"}
    g.restruct()
    assert _locs(g, 0, rengar) == []                         # not while defending
    assert enemy in g.units_at(("bf", 1))


def test_hunters_circle_counts_a_token_as_the_first_unit_played_there(db):
    # "For each player, the first unit or gear they play here on their turn costs [1] less." Playing a token is
    # playing a unit (CR 185.2.a), so a token played there first uses up the discount.
    g = main_phase(db, [_deck(db, "reksai_void_burrower"), _deck(db, "viktor_herald")])
    _clear_bfs(g)
    circle = next(i for i, bf in enumerate(g.battlefields) if g.objects[bf.uid].defn.name == "Hunters' Circle") \
        if any(g.objects[bf.uid].defn.name == "Hunters' Circle" for bf in g.battlefields) else None
    if circle is None:
        circle = 0
        g.objects[g.battlefields[0].uid].defn = _card(db, "Hunters' Circle")
    loc = ("bf", circle)
    g.battlefields[circle].controller = 0
    u = give(g, 0, "Hunting Dog", db)
    g.restruct()
    full = _card(db, "Hunting Dog").energy
    assert g.card_cost(0, u, "hand", loc)[0] == full - 1
    g.play_token(0, "Recruit", loc, Context(0))
    g.restruct()
    assert g.card_cost(0, u, "hand", loc)[0] == full


def test_effect_plays_offer_the_cards_own_locations_and_skip_rockfall_path(db):
    # Void Burrower "banish one, then play it": the location choice used only base + controlled battlefields, so it
    # missed "play me to an open battlefield" and offered Rockfall Path (where the play then silently failed).
    g = main_phase(db, [_deck(db, "reksai_void_burrower"), _deck(db, "viktor_herald")])
    _clear_bfs(g, db)
    g.objects[g.battlefields[1].uid].defn = _card(db, "Rockfall Path")
    g.battlefields[1].controller = 0
    rs = put(g, db, 0, "Rek'Sai, Breacher", ("base", 0))
    scout = give(g, 0, "Sai Scout", db)
    g.players[0].hand.remove(scout)
    g.objects[scout].zone = "deck"
    g.players[0].deck.remove(scout) if scout in g.players[0].deck else None
    g.players[0].deck.insert(0, scout)
    _ready_runes(g, 0)
    g.emit("conquer", player=0, loc=("bf", 1), bf=1, units=(rs,))
    g.dirty = True
    seen = []

    def pick(d):
        if d.kind == "order_triggers":
            return next(o for o, lab in zip(d.options, d.labels) if lab == "Void Burrower")
        if d.kind == "yesno":
            return True
        if d.kind == "pick_many" and (scout,) in d.options:
            return (scout,)
        if d.kind == "choose_location":
            seen.append(list(d.options))
            return ("bf", 0)
        return None
    _drive(g, pick=pick)
    assert seen == [[("base", 0), ("bf", 0)]]
    assert g.objects[scout].zone == "board" and g.objects[scout].location == ("bf", 0)


# ----------------------------------------------------------------------------- 2026-11-08 00:20 run: Riven / Vex
def test_vex_stuns_token_units_an_opponent_plays(db):
    # "When an opponent plays a unit while I'm at a battlefield, [Stun] it." Token units are played too (CR 185.2.a);
    # Vex used the "plays a card" trigger, which skips tokens.
    for vex_loc, stunned in ((("bf", 0), True), (("base", 0), False)):
        g = main_phase(db, [_deck(db, "vex_gloomist"), _deck(db, "viktor_herald")])
        put(g, db, 0, "Vex, Apathetic", vex_loc)
        tok = g.play_token(1, "Recruit", ("base", 1), Context(1))
        settle(g)
        assert bool(g.objects[tok].stunned) == stunned


def test_tornado_warrior_from_face_down_empowers_something_here_until_end_of_turn(db):
    # "When you play me from face down, you may empower something here. Disempower it at end of turn." The auto-script
    # looked for a unit with the tag "Something", so the trigger could never choose anything.
    g = main_phase(db, [_deck(db, "vex_gloomist"), _deck(db, "riven_exile")])
    paws = put(g, db, 0, "Steel Paws", ("bf", 0))
    elsewhere = put(g, db, 0, "Forecaster", ("base", 0))
    g.set_bf_controller(0, 0)
    tw = give(g, 0, "Tornado Warrior", db)
    assert g.do_hide(0, tw, ("bf", 0))
    g.objects[tw].facedown_turn = g.turn - 1
    _ready_runes(g, 0)
    d = g.run()
    flip = next(o for o in d.options if o[0] == "play" and o[1] == tw)
    g.choose(flip)
    offered = []

    def pick(d):
        if d.kind == "yesno":
            return True
        if d.kind in ("choose", "choose_many") and paws in d.options:
            offered.append(list(d.options))
            return paws
        return None
    _drive(g, pick=pick)
    assert offered and elsewhere not in offered[0] and tw in offered[0]
    assert g.objects[paws].empowered and g.chars(paws).might == 7          # [Empowered] — I have +7 [M]
    g.choose(("end_turn",))
    _drive(g, stop=lambda d: g.turn_player == 1)
    assert not g.objects[paws].empowered


@pytest.mark.parametrize("name", ["Faithful Manufactor", "Mischievous Marai", "Blitzcrank, Impassive"])
def test_when_you_play_me_here_means_the_battlefield_played_to(db, name):
    # "When you play me" triggers go on the chain while the unit is still there, so their "here" was empty: Faithful
    # Manufactor made no Recruit, Mischievous Marai dealt nothing and Blitzcrank moved nobody.
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    g.set_bf_controller(0, 0)
    put(g, db, 0, "Forecaster", ("bf", 0))
    foe_here = put(g, db, 1, "Forecaster", ("bf", 0))
    foe_base = put(g, db, 1, "Forecaster", ("base", 1))
    g.set_bf_controller(0, 0)
    u = give(g, 0, name, db)
    _ready_runes(g, 0)
    for r in list(g.players[0].rune_deck)[:4]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone, g.objects[r].exhausted = "board", False
    g.restruct()
    d = g.run()
    g.choose(("play", u, ("bf", 0)))
    _drive(g, pick=lambda d: True if d.kind == "yesno" else (foe_base if foe_base in d.options else
                                                             (foe_here if foe_here in d.options else None)))
    assert g.objects[u].location == ("bf", 0)
    if name == "Faithful Manufactor":
        assert [x for x, o in g.objects.items() if o.zone == "board" and o.defn.name == "Recruit"
                and o.location == ("bf", 0)]
    elif name == "Mischievous Marai":
        assert g.objects[foe_here].zone == "trash"                      # 2 damage kills the 1 Might Forecaster
    else:
        # "move an enemy unit to here" (it then fights there)
        assert any(isinstance(e, dict) and e.get("kind") == "move" and e.get("uid") == foe_base for e in g.events)
        assert g.objects[foe_base].location != ("base", 1)


# ----------------------------------------------------------------------------- 2026-11-08 05:20 run: misparsed cards
def _cast(g, db, p, name, pick):
    """Give `name` to player p, make it affordable, play it and drive with pick."""
    u = give(g, p, name, db)
    for r in list(g.players[p].rune_deck)[:6]:
        g.players[p].rune_deck.remove(r)
        g.players[p].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, p)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u))
    _drive(g, pick=pick)
    return u


def _fresh(db, deck="vex_gloomist"):
    g = main_phase(db, [_deck(db, deck), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    return g


def test_no_selector_uses_a_tag_no_card_has(db):
    # The auto-scripter turned phrases like "something else", "it instead" and "an opponent" into unit tags, so the
    # choice was always empty (Tornado Warrior, Sudden Storm, Possession, Ocean Drake, ...).
    tags = {t.lower() for c in db for t in (c.tags or [])}
    bad = []
    for c in db:
        if c.script_status == "partial":
            continue
        for a in list(c.abilities) + list(getattr(c, "effect_abilities", []) or []):
            for i in (getattr(a, "target_code", None) or []) + list(getattr(a, "code", None) or []):
                sel = getattr(i, "sel", None)
                if sel is not None and any(t.lower() not in tags for t in (getattr(sel, "tags", None) or ())):
                    bad.append((c.name, str(sel)))
    assert not bad, bad


def test_scuttle_crab_reveals_the_opponents_hand_and_gains_xp(db):
    g = _fresh(db)
    sc = put(g, db, 0, "Scuttle Crab", ("base", 0))
    g.do_kill([sc], Context(0))
    settle(g)
    assert g.players[0].xp == 1 and g.peek_facedown.get(0) == g.turn
    assert g.players[1].hand and all(u in g.known.get(0, {}) for u in g.players[1].hand)


def test_sudden_storm_and_monster_harpoon_deal_4_instead(db):
    for name, setup, want in (("Sudden Storm", "attacker", 4), ("Sudden Storm", None, 2),
                              ("Monster Harpoon", "facedown", 4), ("Monster Harpoon", None, 2)):
        g = _fresh(db, "akali_rogue")                             # Fury runes
        g.set_bf_controller(0, 1)
        foe = put(g, db, 1, "Thousand-Tailed Watcher", ("bf", 0))   # 7 Might: the damage stays on it
        if setup == "attacker":
            g.objects[foe].designation = "attacker"
        if setup == "facedown":
            hid = give(g, 0, "Tornado Warrior", db)
            g.set_bf_controller(1, 0)
            assert g.do_hide(0, hid, ("bf", 1))
        g.restruct()
        _cast(g, db, 0, name, lambda d: foe if d.kind in ("choose", "choose_many") and foe in d.options else None)
        assert g.objects[foe].damage == want, (name, setup)


def test_possession_takes_control_and_recalls(db):
    g = _fresh(db)
    g.set_bf_controller(0, 1)
    foe = put(g, db, 1, "Forecaster", ("bf", 0))
    _cast(g, db, 0, "Possession", lambda d: foe if d.kind in ("choose", "choose_many") and foe in d.options else None)
    assert g.objects[foe].controller == 0 and g.objects[foe].location == ("base", 0)


def test_ekko_recurrent_recycles_itself_to_ready_your_runes(db):
    g = _fresh(db)
    ek = put(g, db, 0, "Ekko, Recurrent", ("base", 0))
    for r in g.players[0].runes:
        g.objects[r].exhausted = True
    g.do_kill([ek], Context(0))
    settle(g)
    assert g.objects[ek].zone == "deck" and g.players[0].runes
    assert not any(g.objects[r].exhausted for r in g.players[0].runes)


def test_ocean_drake_can_return_any_non_dragon_unit(db):
    g = _fresh(db)
    foe = put(g, db, 1, "Forecaster", ("base", 1))
    offered = []

    def pick(d):
        if d.kind == "yesno":
            return True
        if d.kind in ("choose", "choose_many") and foe in d.options:
            offered.append(d.options)
            return foe
        return None
    _cast(g, db, 0, "Ocean Drake", pick)
    assert g.objects[foe].zone == "hand"


def test_ravenbloom_prefect_banishes_itself_to_banish_an_opponents_gear(db):
    g = _fresh(db)
    pf = put(g, db, 0, "Ravenbloom Prefect", ("base", 0))
    gold = g.play_token(1, "Gold", ("base", 1), Context(1))
    _drive(g, pick=lambda d: True if d.kind == "yesno" else None)
    assert g.objects[pf].zone == "banish" and g.objects[gold].zone != "board"


def test_royal_entourage_exhausts_a_legend(db):
    g = _fresh(db)
    leg = next(u for u, o in g.objects.items() if o.zone == "board" and o.location == ("legend", 1))
    g.objects[leg].exhausted = False

    def pick(d):
        if any(lab.startswith("exhaust a legend") for lab in d.labels):
            return next(o for o, lab in zip(d.options, d.labels) if lab.startswith("exhaust a legend"))
        if d.kind in ("choose", "choose_many") and leg in d.options:
            return leg
        return None
    _cast(g, db, 0, "Royal Entourage", pick)
    assert g.objects[leg].exhausted


def test_first_move_triggers_miss_fortune_and_blade_twirler(db):
    g = _fresh(db)
    mf = put(g, db, 0, "Miss Fortune, Captain", ("base", 0))
    bt = put(g, db, 0, "Blade Twirler", ("base", 0))
    rune = g.players[0].runes[0]
    g.objects[rune].exhausted = True
    trash0 = len([o for o in g.objects.values() if o.zone == "trash" and o.owner == 1])
    g.do_move([mf, bt], ("bf", 0), Context(0))
    players = []

    def pick(d):
        if d.kind == "pick_many" and (rune,) in d.options:
            return (rune,)
        if d.kind == "choose_player":
            players.append(list(d.options))
            return 1
        return None
    settle(g, picks=()) if False else _drive(g, pick=pick)
    assert not g.objects[rune].exhausted
    assert players == [[0, 1]]                                       # "choose a player": either one


# ----------------------------------------------------------------------------- 2026-11-08 10:20 run: unset variables
def test_that_player_is_the_player_whose_beginning_phase_it_is(db):
    # "At the start of each player's first Beginning Phase, that player gains 1 point / channels 1 rune." "That player"
    # was never stored, so the battlefield's controller got it (P0, if they took it on turn 1, scored on P1's turn).
    for name in ("The Arena's Greatest", "Obelisk of Power"):
        g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
        g.objects[g.battlefields[0].uid].defn = _card(db, name)
        g.set_bf_controller(0, 0)
        g.restruct()
        pts, runes = [p.points for p in g.players], [len(p.runes) for p in g.players]
        g.run()
        g.choose(("end_turn",))
        _drive(g, stop=lambda d: g.turn_player == 1 and g.phase == "main" and d.kind == "action" and not g.chain)
        if name == "The Arena's Greatest":
            assert g.players[0].points == pts[0] and g.players[1].points >= pts[1] + 1
        else:
            assert len(g.players[0].runes) == runes[0]
            assert len(g.players[1].runes) >= runes[1] + 3            # 2 channelled + 1 from Obelisk (3 on their 1st turn: +1)


def test_lillia_plays_the_sprite_where_she_moved_from(db):
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    li = put(g, db, 0, "Lillia, Fae Fawn", ("bf", 0))
    g.do_move([li], ("base", 0), Context(0))
    settle(g)
    sprites = [o.location for o in g.objects.values() if o.zone == "board" and o.defn.name == "Sprite"]
    assert sprites == [("bf", 0)]


def test_attack_triggers_fire_once_per_combat(db):
    """CR 383.4.e.2.a: a unit that loses and regains the Attacker designation in one combat doesn't attack again;
    a unit that joins the combat late attacks once (CR 466.2.c.3.a)."""
    g = _fresh(db)
    a = put(g, db, 0, "Thousand-Tailed Watcher", ("bf", 0))
    d = put(g, db, 1, "Thousand-Tailed Watcher", ("bf", 0))
    seen = []
    real = g.emit
    g.emit = lambda kind, **kw: (seen.append((kind, kw.get("uid"))), real(kind, **kw))[1]
    g.battlefields[0].contested_by = 0
    g._begin_showdown(0)
    assert g.combat is not None and g.objects[a].designation == "attacker"
    assert seen.count(("attack", a)) == 1 and seen.count(("defend", d)) == 1
    g.objects[a].location = "base"          # leaves the combat ...
    g._cleanup_once()
    assert g.objects[a].designation is None
    g.objects[a].location = ("bf", 0)       # ... and comes back: no new attack trigger
    g._cleanup_once()
    assert g.objects[a].designation == "attacker"
    assert seen.count(("attack", a)) == 1
    late = put(g, db, 0, "Thousand-Tailed Watcher", ("bf", 0))
    g._cleanup_once()
    assert g.objects[late].designation == "attacker" and seen.count(("attack", late)) == 1


def test_choose_a_friendly_unit_triggers_once_per_friendly_unit(db):
    """'When you choose a friendly unit' triggers for each friendly unit a spell chooses, and never for a spell that
    chooses only enemies (Blade Dancer's auto-script fired on any target)."""
    g = main_phase(db, [_deck(db, "irelia_blade_dancer"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    a, b = put(g, db, 0, "Forecaster", "base"), put(g, db, 0, "Forecaster", "base")
    dancer = put(g, db, 0, "Blade Dancer", "base")
    foe = put(g, db, 1, "Forecaster", ("bf", 0))
    asks = []

    def pick(d):
        if d.kind == "yesno":
            asks.append(d.labels[0])
            return False
        return None
    _cast(g, db, 0, "Charm", lambda d: foe if d.kind == "choose" and foe in d.options else pick(d))
    assert asks == []                                   # Charm chose only an enemy unit
    first = []
    _cast(g, db, 0, "Defiant Dance", lambda d: (first.append(1) or a) if d.kind == "choose" and a in d.options and not first
          else (b if d.kind == "choose" and b in d.options else pick(d)))
    irelia = [x for x in asks if "Irelia" in x]
    assert len(irelia) == 2                             # one Irelia trigger per chosen friendly unit
    assert len(asks) == 4                               # and one Blade Dancer trigger per chosen friendly unit


def test_countered_flow_spell_is_banished(db):
    """CR 829.1.b.1: a spell played for its Flow cost is banished if it leaves the chain any way other than its own
    execution, so a countered Lightning Rush must not go back to the trash to be played again."""
    g = main_phase(db, [_deck(db, "kennen_tempest"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    u = give(g, 0, "Lightning Rush", db)
    g._to_zone(g.objects[u], "trash")
    for r in list(g.players[0].rune_deck)[:6]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u))
    _drive(g, stop=lambda d: any(it.uid == u and it.finalized for it in g.chain))
    item = next(it for it in g.chain if it.uid == u)
    assert item.ctx.played_from == "trash"
    assert g.do_counter(item.id)
    assert g.objects[u].zone == "banish"


def test_hard_bargain_repeat_on_one_spell_and_never_itself(db):
    """Hard Bargain ([Repeat] [2], "Counter a spell unless its controller pays [2]"): it can't choose itself while it is
    being played (only finalized spells on the chain, CR 355.9.a.2), and once its first execution counters the spell,
    the repeat has nothing to counter, so nobody is asked to pay again (CR 820.1.d.2)."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    put(g, db, 0, "Forecaster", "base")
    s, hb = give(g, 0, "Discipline", db), give(g, 1, "Hard Bargain", db)
    for p in (0, 1):
        for r in list(g.players[p].rune_deck)[:8]:
            g.players[p].rune_deck.remove(r)
            g.players[p].runes.append(r)
            g.objects[r].zone = "board"
        _ready_runes(g, p)
    g.run()
    g.choose(("play", s))
    chooses, asked = [], []
    for _ in range(80):
        d = g.run()
        if d is None or (d.kind == "action" and not g.chain):
            break
        if d.player == 1 and d.kind == "action" and ("play", hb) in d.options:
            g.choose(("play", hb))
        elif d.player == 1 and d.kind == "additional_cost":
            g.choose(True)                                   # pay Repeat
        elif d.player == 1 and d.kind == "choose":
            chooses.append(list(d.options))
            g.choose(s)
        elif d.player == 0 and d.kind == "pay" and "decline" in d.options:
            asked.append(1)
            g.choose("decline")
        else:
            g.choose(("pass",) if ("pass",) in d.options else d.options[0])
    assert all(hb not in opts for opts in chooses)
    assert g.objects[s].zone == "trash"                      # countered by the first execution
    assert len(asked) == 1                                   # the repeat found no spell and asked nothing


def test_not_so_fast_counters_the_ability_that_chooses_my_unit(db):
    """Not So Fast ("Counter an enemy spell or ability that chooses a friendly unit or gear"): when one enemy source has
    two abilities on the chain, it counters the one that chose my unit, not just the first one from that source."""
    from riftsim.core.objects import ChainItem
    from riftsim.core.vm import Context
    g = _fresh(db, "irelia_blade_dancer")
    mine = put(g, db, 0, "Forecaster", "base")
    theirs = put(g, db, 1, "Forecaster", ("base", 1))
    src = put(g, db, 1, "Forecaster", ("base", 1), exclude=(theirs,))
    items = []
    for i, tgt in enumerate((theirs, mine)):            # older item chooses their own unit, newer one chooses mine
        it = ChainItem(900 + i, "ability", 1, uid=src, label=f"ability {i}")
        it.cost, it.finalized, it.ctx, it.code = {"energy": 0, "power": []}, True, Context(1, src), []
        it.ctx.vars["t"] = tgt
        it.ctx.vars["__targets"] = [("t", None)]
        g.chain.append(it)
        items.append(it)
    g.priority = 0
    _cast(g, db, 0, "Not So Fast", lambda d: src if d.kind == "choose" and src in d.options else None)
    assert items[1].countered and not items[0].countered


def test_repeat_pays_deflect_again_for_its_second_choice(db):
    """Deflect is paid "for each time they choose [me]" (CR 809.1.c): Blood Rush with [Repeat] choosing an enemy
    Tianna Crownguard ([Deflect]) for both executions pays [A] twice, not once."""
    g = _fresh(db, "akali_rogue")
    tianna = put(g, db, 1, "Tianna Crownguard", ("base", 1))
    n = len(g.events)

    def pick(d):
        if d.kind == "choose" and tianna in d.options:
            return tianna
        if d.kind == "additional_cost":
            return True
        if d.kind == "pay":
            return d.options[0]
        return None
    _cast(g, db, 0, "Blood Rush", pick)
    power = sum(len(e["power"]) for e in g.events[n:] if e["kind"] == "pay" and e["player"] == 0)
    assert power == 2                                  # Blood Rush has no Power cost: both are Deflect


def test_repeat_choices_count_as_chosen(db):
    """Both executions' choices are made while playing a Repeat spell (CR 820.2), so "When you choose a friendly unit"
    (Irelia, Blade Dancer) triggers for the repeat's unit too, not only for the first execution's."""
    g = main_phase(db, [_deck(db, "irelia_blade_dancer"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    a, b = put(g, db, 0, "Forecaster", "base"), put(g, db, 0, "Forecaster", "base")
    order, asks = [a, b], []

    def pick(d):
        if d.kind == "choose" and order and order[0] in d.options:
            return order.pop(0)
        if d.kind == "additional_cost":
            return True
        if d.kind == "yesno":
            asks.append(d.labels[0])
            return False
        return None
    _cast(g, db, 0, "Feral Strength", pick)
    assert sum("Irelia" in x for x in asks) == 2


def test_hidden_guards_plays_its_sand_soldier_at_that_battlefield(db):
    """CR 811.1.d.5: a hidden spell that plays a unit plays it at the battlefield it was hidden at. Guards! ("Play a
    2 [M] Sand Soldier unit token") played from facedown used to offer base or any battlefield you control."""
    g = _fresh(db, "azir_emperor")
    g.battlefields[0].controller = g.battlefields[1].controller = 0
    put(g, db, 0, "Forecaster", ("bf", 0))
    put(g, db, 0, "Forecaster", ("bf", 1))
    u = give(g, 0, "Guards!", db)
    assert g.do_hide(0, u, ("bf", 1))
    g.objects[u].facedown_turn = g.turn - 1              # hidden last turn: it may be played now
    _ready_runes(g, 0)
    g.restruct()
    d = g.run()
    opt = next(o for o in d.options if o[0] == "play" and o[1] == u)
    g.choose(opt)
    _drive(g, pick=lambda d: False if d.kind == "yesno" else None)
    toks = [o for o in g.objects.values() if o.zone == "board" and o.defn.name == "Sand Soldier"]
    assert [o.location for o in toks] == [("bf", 1)]


def _set_runes(g, db, p, spec):
    """Give player p exactly these runes: [(domain, exhausted)]."""
    rdefs = {c.domains[0]: c for c in db if c.type == "rune" and len(c.domains) == 1}
    ps = g.players[p]
    while len(ps.runes) < len(spec):
        r = ps.rune_deck.pop(0)
        ps.runes.append(r)
        g.objects[r].zone = "board"
    for r in ps.runes[len(spec):]:
        ps.runes.remove(r)
        ps.rune_deck.append(r)
        g.objects[r].zone = "rune_deck"
    for r, (dom, ex) in zip(ps.runes, spec):
        o = g.objects[r]
        o.defn, o.domain, o.exhausted = rdefs[dom], dom, ex
    g.pending = None
    g.restruct()


def _play_from_hand(g, p, u, pick):
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u and (len(o) < 3 or o[2][0] == "base")))
    seen = []

    def wrap(d):
        seen.append(d)
        return pick(d)
    _drive(g, pick=wrap)
    return seen


def test_ezreal_reduces_an_optional_cost_by_1_or_a_power_the_players_pick(db):
    """Ezreal, Prodigy: "Optional additional costs you pay cost [1] or [A] less." The player picks, so Blast Corps
    Cadet's [1][Fury] can cost [Fury] or [1]. It always took the power off, so with only an exhausted rune left to
    recycle (power but no energy) the [1] was demanded and the additional cost was never offered."""
    g = _fresh(db, "kennen_tempest")
    put(g, db, 0, "Ezreal, Prodigy", "base")
    assert g.optional_cost_variants(0, 1, ["fury"]) == [(1, []), (0, ["fury"])]
    enemy = put(g, db, 1, "Forecaster", ("bf", 0))
    cadet = give(g, 0, "Blast Corps Cadet", db)
    _set_runes(g, db, 0, [("fury", False), ("fury", False), ("fury", True)])
    n = len(g.events)
    seen = _play_from_hand(g, 0, cadet, lambda d: True if d.kind == "additional_cost" else
                           (enemy if d.kind == "choose" and enemy in d.options else None))
    assert any(d.kind == "additional_cost" for d in seen)
    pays = [e for e in g.events[n:] if e["kind"] == "pay" and e["player"] == 0]
    assert sum(e["energy"] for e in pays) == 2 and sum(len(e["power"]) for e in pays) == 1   # [2] + [Fury]
    assert g.objects[enemy].damage == 2 or g.objects[enemy].zone != "board"

    # three ready runes: both ways are offered ([1] less: exhaust 3; [Fury] less: exhaust 2, recycle 1)
    g = _fresh(db, "kennen_tempest")
    put(g, db, 0, "Ezreal, Prodigy", "base")
    cadet = give(g, 0, "Blast Corps Cadet", db)
    _set_runes(g, db, 0, [("fury", False)] * 3)
    pays = []
    _play_from_hand(g, 0, cadet, lambda d: True if d.kind == "additional_cost" else
                    (pays.append(d) or d.options[0] if d.kind == "pay" else None))
    plans = pays[0].options
    assert any(not any(a[0] == "rc" for a in pl[0]) for pl in plans if pl != "decline")
    assert any(any(a[0] == "rc" for a in pl[0]) for pl in plans if pl != "decline")


def test_pay_x_as_an_additional_cost_is_paid_with_the_cost(db):
    """CR 357: additional costs are added to the total cost and paid together. Sea Monkey's "you may pay [1] as an
    additional cost" was paid on its own first, so with exactly [2] the player could pay the [1] and then not afford
    the card (it left the chain). It is only offered when [3] can be paid, and paying it still buffs Sea Monkey."""
    g = _fresh(db, "kennen_tempest")
    sm = give(g, 0, "Sea Monkey", db)
    _set_runes(g, db, 0, [("body", False)] * 2)
    seen = _play_from_hand(g, 0, sm, lambda d: True if d.kind in ("additional_cost", "yesno") else None)
    assert not any(d.kind in ("additional_cost", "yesno") for d in seen)
    assert g.objects[sm].zone == "board" and not g.objects[sm].buffs

    g = _fresh(db, "kennen_tempest")
    sm = give(g, 0, "Sea Monkey", db)
    _set_runes(g, db, 0, [("body", False)] * 3)
    seen = _play_from_hand(g, 0, sm, lambda d: True if d.kind == "additional_cost" else None)
    assert any(d.kind == "additional_cost" for d in seen)
    assert g.objects[sm].zone == "board" and g.objects[sm].buffs
    assert all(g.objects[r].exhausted for r in g.players[0].runes)


def test_vex_apathetic_only_stops_its_controller_moving_the_unit(db):
    """Vex, Apathetic: "When an opponent plays a unit while I'm at a battlefield, [Stun] it. They can't move it this
    turn." Only that opponent is locked: Vex's controller may still move it with Charm ("Move an enemy unit")."""
    g = _fresh(db, "master_yi_wuju")             # calm runes for Charm
    put(g, db, 0, "Vex, Apathetic", ("bf", 0))
    tok = g.play_token(1, "Recruit", ("base", 1), Context(1))
    settle(g)
    assert g.objects[tok].stunned
    assert not g.valid_destination(tok, ("bf", 1), standard=True)          # its controller can't move it
    assert not g.valid_destination(tok, ("bf", 1), mover=1)
    assert g.valid_destination(tok, ("bf", 1), mover=0)
    _cast(g, db, 0, "Charm", lambda d: tok if d.kind == "choose" and tok in d.options else
          (("bf", 1) if d.kind == "choose_location" else None))
    assert g.objects[tok].location == ("bf", 1)


def test_rhasa_played_from_the_trash_does_not_count_itself(db):
    """Rhasa the Sunderer ("I cost [1] less for each card in your trash"): played from the trash with Last Rites, it
    moves to the chain before its cost is set (CR 354.1, 357), so it is not one of the cards in your trash."""
    g = _fresh(db, "kennen_tempest")
    rh = give(g, 0, "Rhasa the Sunderer", db)
    base = g.objects[rh].base_defn().energy
    others = [give(g, 0, "Gust", db) for _ in range(2)]
    for u in others:
        g._to_zone(g.objects[u], "trash")
    assert g.card_cost(0, rh, "hand")[0] == max(0, base - 2)
    g._to_zone(g.objects[rh], "trash")
    assert g.card_cost(0, rh, "trash")[0] == max(0, base - 2)


def test_cull_the_weak_each_player_picks_as_it_resolves(db):
    """Cull the Weak ("Each player kills one of their units") doesn't target (CR 355.10.e): each player, the caster
    too, picks as it resolves. It was chosen while playing, so it couldn't be played without a unit of your own, and
    the picks were locked before the opponent could respond."""
    g = _fresh(db, "viktor_herald")
    a, b = put(g, db, 1, "Forecaster", ("base", 1)), put(g, db, 1, "Forecaster", ("base", 1))
    picks = []

    def pick(d):
        if d.kind == "choose" and b in d.options:
            picks.append(d.player)
            return b
        return None
    _cast(g, db, 0, "Cull the Weak", pick)                # P0 has no units: still playable
    assert picks == [1]
    assert g.objects[b].zone == "trash" and g.objects[a].zone == "board"

    g = _fresh(db, "viktor_herald")
    mine = put(g, db, 0, "Forecaster", ("base", 0))
    theirs = put(g, db, 1, "Forecaster", ("base", 1))
    item = []

    def watch(d):
        if d.kind == "action" and g.chain and not item:
            item.append(dict(g.chain[-1].ctx.vars))          # nothing picked while it is on the chain
        return None
    _cast(g, db, 0, "Cull the Weak", watch)
    assert item and "__k1" not in item[0] and "__k2" not in item[0]
    assert g.objects[mine].zone == "trash" and g.objects[theirs].zone == "trash"


def _cast_with(g, db, p, name, runes, pick):
    u = give(g, p, name, db)
    _set_runes(g, db, p, runes)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u))
    _drive(g, pick=pick)
    return u


def test_next_spell_bonus_damage_goes_to_that_spells_every_deal(db):
    """Ravenborn Tome: "The next spell you play this turn deals 1 Bonus Damage." It belongs to the next spell played
    (CR 2955 example): each of Falling Star's two Deal actions gets it, and a spell that deals nothing still uses it up.
    It was spent by the first Deal of any source (an ability's Deal wasted it) and given to one Deal only."""
    from riftsim.core import ops as O
    tome = _card(db, "Ravenborn Tome")
    assert any(isinstance(i, O.DelayedPassive) and i.kind == "bonus_damage" for a in tome.abilities for i in a.code)
    g = _fresh(db, "akali_rogue")
    a, b = put(g, db, 1, "Rhasa the Sunderer", ("base", 1)), put(g, db, 1, "Rhasa the Sunderer", ("base", 1))
    g.add_turn_effect(Context(0, None), "bonus_damage", {"amount": 1, "spell_only": True}, uses=1)   # what the Tome does
    order = [a, b]
    _cast_with(g, db, 0, "Falling Star", [("fury", False)] * 4,
               lambda d: order.pop(0) if d.kind == "choose" and order and order[0] in d.options else None)
    assert (g.objects[a].damage, g.objects[b].damage) == (4, 4)

    g = _fresh(db, "akali_rogue")
    a = put(g, db, 1, "Rhasa the Sunderer", ("base", 1))
    g.add_turn_effect(Context(0, None), "bonus_damage", {"amount": 1, "spell_only": True}, uses=1)
    _cast_with(g, db, 0, "Discipline", [("calm", False)] * 4, lambda d: None)      # deals nothing, still the next spell
    _cast_with(g, db, 0, "Falling Star", [("fury", False)] * 4, lambda d: a if d.kind == "choose" and a in d.options else None)
    assert g.objects[a].damage == 6


def test_that_battlefield_in_a_trigger_is_the_events_battlefield(db):
    """Irresistible Faefolk ("When I move to a battlefield, you may move an enemy unit to that battlefield"), Vex,
    Mocking and Exemplar of Demacia read "that battlefield" from a variable nothing set, so the move went nowhere."""
    for name in ("Irresistible Faefolk", "Vex, Mocking", "Exemplar of Demacia"):
        assert any(getattr(a, "store", {}).get("loc") == "__bl" for a in _card(db, name).abilities), name
    g = _fresh(db, "sett_the_boss")
    f = put(g, db, 0, "Irresistible Faefolk", ("base", 0))
    e = put(g, db, 1, "Forecaster", ("base", 1))
    moved = []
    g.pending = None
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and f in o[1] and o[-1] == ("bf", 0)))
    for _ in range(40):
        d = g.run()
        if any(ev["kind"] == "move" and ev.get("uid") == e for ev in g.events):
            moved.append(True)
            break
        if d is None or (d.kind == "action" and not g.chain):
            break
        g.choose(True if d.kind == "yesno" else (e if d.kind == "choose" and e in d.options else
                 (("pass",) if ("pass",) in d.options else d.options[0])))
    assert moved


def test_you_may_pay_to_affect_a_unit_chooses_it_as_the_trigger_goes_on_the_chain(db):
    """Kennen, Keeper of Balance: "When you play me or I attack, you may pay [2] to [Stun] a unit." The unit is a
    target, chosen as the trigger goes on the chain and independently of the decision to pay (CR 355.5, 355.12,
    403.2); it was picked at resolution after paying, so nobody could respond to it. Same for Icevale Archer,
    Sinister Poro, Mask Mother, Portable Portal and Exemplar of Demacia."""
    for name in ("Kennen, Keeper of Balance", "Icevale Archer", "Sinister Poro", "Mask Mother", "Portable Portal",
                 "Exemplar of Demacia"):
        trig = next(a for a in _card(db, name).abilities if getattr(a, "targets", None) is not None and a.targets)
        assert any(type(i).__name__ == "Choose" for i in trig.targets), name
    g = _fresh(db, "viktor_herald")
    enemy = put(g, db, 1, "Forecaster", ("base", 1))
    kennen = give(g, 0, "Kennen, Keeper of Balance", db)
    _set_runes(g, db, 0, [("chaos", False)] * 7)
    order = []

    def pick(d):
        if d.kind == "choose" and enemy in d.options:
            order.append(("choose", bool(g.chain)))
            return enemy
        if d.kind == "yesno":
            order.append(("yesno", bool(g.chain)))
            return True
        return None
    _play_from_hand(g, 0, kennen, pick)
    assert [k for k, _ in order] == ["yesno", "choose"]       # the may, then the target, both as it goes on the chain
    assert g.objects[enemy].stunned


def test_modes_and_their_targets_are_chosen_as_the_ability_goes_on_the_chain(db):
    """CR 355.3 / 403.2: the mode of a "choose one" ability is chosen as it is put on the chain, then that mode's
    targets (355.5). Udyr, Wildman's "Spend my buff: Choose one ..." asked for the mode and the unit only when it
    resolved, after both players had passed, so the opponent could never see what it would do."""
    g = _fresh(db, "sett_the_boss")
    udyr = put(g, db, 0, "Udyr, Wildman", ("base", 0))
    g.objects[udyr].buffs = 1
    enemy = put(g, db, 1, "Forecaster", ("bf", 0))
    put(g, db, 1, "Forecaster", ("bf", 0), exclude=(enemy,))
    g.pending = None
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "activate" and o[1] == udyr))
    order = []

    def pick(d):
        if d.kind == "mode":
            order.append("mode")
            return next(o for o, lab in zip(d.options, d.labels) if lab.startswith("Stun"))
        if d.kind == "choose" and enemy in d.options:
            order.append("choose")
            return enemy
        if d.kind == "action" and ("pass",) in d.options and g.chain:
            order.append("pass")
        return None
    _drive(g, pick=pick)
    assert order[:2] == ["mode", "choose"] and "pass" in order[2:]
    assert g.objects[enemy].stunned
    # with no unit at a battlefield, the Deal and Stun modes can't choose a target, so they aren't offered (CR 355.8)
    g = _fresh(db, "sett_the_boss")
    udyr = put(g, db, 0, "Udyr, Wildman", ("base", 0))
    g.objects[udyr].buffs = 1
    g.pending = None
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "activate" and o[1] == udyr))
    d = g.run()
    assert d.kind == "mode" and d.labels == ["Ready me", "Give me [Ganking] this turn"]


def test_a_leading_you_may_is_decided_and_its_cost_paid_as_the_trigger_goes_on_the_chain(db):
    """CR 383.3.a: "When ..., you may ..." is decided as the trigger is finalized; declining removes it from the chain
    (it never triggered). CR 383.3.b: a cost right after that "you may" (Kennen, Keeper of Balance: "you may pay [2]
    to [Stun] a unit") is the trigger's base cost, paid then. Both used to happen at resolution."""
    for accept in (False, True):
        g = _fresh(db, "viktor_herald")
        enemy = put(g, db, 1, "Forecaster", ("base", 1))
        kennen = give(g, 0, "Kennen, Keeper of Balance", db)
        _set_runes(g, db, 0, [("chaos", False)] * 7)
        n = len(g.events)
        _play_from_hand(g, 0, kennen, lambda d: accept if d.kind == "yesno" else
                        (enemy if d.kind == "choose" and enemy in d.options else None))
        evs = g.events[n:]
        trig = [e for e in evs if e["kind"] == "trigger" and e.get("source") == kennen]
        assert len(trig) == 1
        tid = trig[0]["item"]
        kinds = [(e["kind"], e.get("item"), e.get("energy")) for e in evs]
        if accept:
            fin = kinds.index(("finalized", tid, None))
            res = next(i for i, k in enumerate(kinds) if k[0] == "resolve" and k[1] == tid)
            pay = next(i for i, k in enumerate(kinds) if k[0] == "pay" and k[2] == 2)
            assert pay < fin < res and g.objects[enemy].stunned
        else:
            assert not any(k[1] == tid and k[0] in ("finalized", "resolve") for k in kinds)
            assert ("trigger_declined", tid, None) in kinds and not g.objects[enemy].stunned


def test_you_may_exhaust_me_is_paid_as_the_trigger_goes_on_the_chain(db):
    """CR 383.3.b: "you may exhaust me [and pay [A]] to ..." makes exhausting the source the trigger's base cost, paid as
    it is finalized (Irelia, Blade Dancer; also Rek'Sai, Void Burrower, Vex, Gloomist, Nasus' Curator of the Sands, Sivir,
    Renata, Exemplar of Demacia). It used to be paid at resolution, so the legend stayed ready on the chain."""
    for name in ("Rek'sai, Void Burrower", "Gloomist", "Curator of the Sands", "Irelia, Blade Dancer", "Exemplar of Demacia"):
        trig = next(a for a in _card(db, name).abilities if type(a).__name__ == "Triggered" and a.targets)
        assert any(type(i).__name__ == "Exhaust" for i in trig.targets), name
    g = _fresh(db, "irelia_blade_dancer")
    legend = next(u for u, o in g.objects.items() if o.zone == "board" and o.location == ("legend", 0))
    unit = put(g, db, 0, "Forecaster", ("base", 0))
    g.objects[unit].exhausted = True
    n = len(g.events)
    _cast_with(g, db, 0, "Discipline", [("calm", False)] * 4,
               lambda d: True if d.kind == "yesno" else (unit if d.kind == "choose" and unit in d.options else None))
    evs = g.events[n:]
    tid = next(e["item"] for e in evs if e["kind"] == "trigger" and e.get("source") == legend)
    kinds = [(e["kind"], e.get("uid"), e.get("item")) for e in evs]
    ex = kinds.index(("event:exhaust", legend, None))
    fin = kinds.index(("finalized", None, tid))
    assert ex < fin and not g.objects[unit].exhausted and g.objects[legend].exhausted


def test_an_if_right_after_the_trigger_condition_is_not_checked_again_on_resolution(db):
    """CR 383.2.a.1: "When you play me, if you control 7 or more runes, ..." (Tomb-Raider Barbara): the "if" is part
    of the trigger condition. Once the trigger is on the chain it resolves even if the runes drop below 7 (Sona's
    example in the rules). Several hand scripts checked the condition again on resolution (Barbara, Kha'Zix, Shen,
    Swain, Poppy, Jarvan IV, Cosmic Vista, Poro Herder, Patched Porobot, Dropboarder)."""
    g = _fresh(db, "nasus_curator")
    gear = put(g, db, 1, "Long Sword", ("base", 1))
    barbara = give(g, 0, "Tomb-Raider Barbara", db)
    _set_runes(g, db, 0, [("calm", False)] * 4 + [("calm", True)] * 4)
    done = []

    def pick(d):
        if g.chain and any(it.kind == "trigger" and it.uid == barbara for it in g.chain) and not done:
            ps = g.players[0]
            while len(ps.runes) > 6:              # "in response": two runes leave
                r = ps.runes.pop()
                ps.rune_deck.append(r)
                g.objects[r].zone = "rune_deck"
            g.restruct()
            done.append(True)
        return gear if d.kind == "choose" and gear in d.options else None
    _play_from_hand(g, 0, barbara, pick)
    assert done and len(g.players[0].runes) == 6
    assert g.objects[gear].zone == "trash"
    for name in ("Shen, Scourge of Shadows", "Shen, Leader of the Kinkou Order", "Swain, Visionary", "Poppy, Paragon",
                 "Jarvan IV, Martial Paragon", "Cosmic Vista", "Poro Herder", "Patched Porobot", "Dropboarder",
                 "Kha'Zix, Mutating Horror"):
        trig = [a for a in _card(db, name).abilities if type(a).__name__ == "Triggered"][-1]
        assert trig.filt is not None and not any(type(i).__name__ == "If" for i in trig.effect), name


def test_a_unit_dying_with_another_does_not_see_its_death(db):
    """CR 383.2.c.2: "When another friendly unit dies, ..." (Viktor, Leader) doesn't trigger when Viktor dies at the
    same time (the rules' own example). It did when the other unit happened to be killed first in the batch."""
    def recruits(g):
        return sum(1 for o in g.objects.values() if o.zone == "board" and o.defn.name == "Recruit")
    for order in (0, 1):
        g = _fresh(db, "viktor_herald")
        a = put(g, db, 0, "Forecaster", ("base", 0))
        v = put(g, db, 0, "Viktor, Leader", ("base", 0))
        g.do_kill([a, v] if order == 0 else [v, a], None, by="damage")
        _drive(g)
        assert recruits(g) == 0, order
        assert getattr(g, "_leaving", frozenset()) == frozenset()
    g = _fresh(db, "viktor_herald")
    a = put(g, db, 0, "Forecaster", ("base", 0))
    put(g, db, 0, "Viktor, Leader", ("base", 0))
    g.do_kill([a], None, by="damage")
    _drive(g)
    assert recruits(g) == 1


def test_the_first_time_a_friendly_unit_dies_counts_deaths_before_the_source_arrived(db):
    """CR 383.1/383.1.b: Wraith of Echoes ("The first time a friendly unit dies each turn, draw 1") only triggers on
    the turn's first friendly death; one that happened before Wraith was on the board still counts. Two units dying
    at the same time are one instance (it draws 1)."""
    def wraith_triggers(g, n):
        return sum(1 for e in g.events[n:] if e["kind"] == "trigger" and g.objects.get(e.get("source")) is not None
                   and g.objects[e["source"]].defn.name == "Wraith of Echoes")
    g = _fresh(db, "viktor_herald")
    a = put(g, db, 0, "Forecaster", ("base", 0))
    g.do_kill([a], None, by="damage")
    _drive(g)
    put(g, db, 0, "Wraith of Echoes", ("base", 0))
    b = put(g, db, 0, "Forecaster", ("base", 0))
    n = len(g.events)
    g.do_kill([b], None, by="damage")
    _drive(g)
    assert wraith_triggers(g, n) == 0
    g = _fresh(db, "viktor_herald")
    put(g, db, 0, "Wraith of Echoes", ("base", 0))
    a = put(g, db, 0, "Forecaster", ("base", 0))
    b = put(g, db, 0, "Forecaster", ("base", 0))
    n = len(g.events)
    g.do_kill([a, b], None, by="damage")
    _drive(g)
    assert wraith_triggers(g, n) == 1


def test_its_controller_is_the_controller_it_had_when_it_left_the_board(db):
    """Hidden Blade: "Kill a unit at a battlefield. Its controller draws 2." The unit is in the trash when the draw
    happens; its controller is the one it had on the board (last known information), not its owner. A unit you had
    taken control of made its owner draw. "Its owner channels" (Retreat) still uses the owner."""
    g = _fresh(db, "akali_rogue")
    u = put(g, db, 1, "Rhasa the Sunderer", ("bf", 0))
    g.objects[u].controller = 0                     # taken control of (Possession and the like)
    g.restruct()
    hands = [len(g.players[0].hand), len(g.players[1].hand)]
    _cast_with(g, db, 0, "Hidden Blade", [("order", False)] * 3, lambda d: u if d.kind == "choose" and u in d.options else None)
    assert g.objects[u].zone == "trash"
    assert [len(g.players[0].hand), len(g.players[1].hand)] == [hands[0] + 2, hands[1]]
    from riftsim.core.scripts.auto_grammar import parse_sentence
    instrs = parse_sentence("its owner channels 1 rune exhausted", {"tcount": 1})
    g.objects[u].temp["__lk_controller"] = 0
    c = Context(0, None)
    c.vars["t"] = u
    ch = instrs[0].then[0] if type(instrs[0]).__name__ == "If" else instrs[0]     # wrapped: ignored if "t" is illegal
    assert ch.player(g, c) == 1


def test_the_awaken_phase_readying_triggers_when_i_become_ready(db):
    """CR 315.1.b / 416.3.a: the Awaken Phase readies with the Ready action, so "When I become ready" (Fretful Feline,
    Jayce, Hammer in Hand) and "When you choose or ready me" (Irelia, Fervent) trigger then. They never did."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    cat = put(g, db, 1, "Fretful Feline", ("base", 1))
    ire = put(g, db, 1, "Irelia, Fervent", ("base", 1))
    for u in (cat, ire):
        g.objects[u].exhausted = True
    g.restruct()
    base = g.chars(cat).might, g.chars(ire).might
    g.run()
    g.choose(("end_turn",))
    _drive(g, stop=lambda d: g.turn_player == 1 and g.phase == "main" and d.kind == "action" and not g.chain)
    assert not g.objects[cat].exhausted and not g.objects[ire].exhausted
    assert (g.chars(cat).might, g.chars(ire).might) == (base[0] + 2, base[1] + 1)
    # "When you ready a friendly unit" (Pirate's Haven) is about units: readying runes doesn't trigger it
    haven = [a for a in _card(db, "Pirate's Haven").abilities if type(a).__name__ == "Triggered"][0]
    g.set_bf_controller(0, 1)
    g.restruct()
    r = g.players[1].runes[0]
    assert haven.matches(g, g.battlefields[0].uid, {"kind": "ready", "uid": cat, "player": 1})
    assert not haven.matches(g, g.battlefields[0].uid, {"kind": "ready", "uid": r, "player": 1})


def test_a_combat_i_was_in_ends_even_after_a_tie_recalled_me(db):
    """Mournful Witness: "When a combat that I was in ends, empower me." After a tie the attackers are recalled before
    the combat ends; Witness was still in that combat (CR 740.2.c: it had a combat designation), so it triggers. Only
    units still at the battlefield counted."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    w = put(g, db, 0, "Mournful Witness", ("base", 0))
    big = put(g, db, 1, "Elnuk Herd", ("bf", 0))
    g.set_bf_controller(0, 1)
    g.objects[big].stunned = True               # deals no damage; Witness's 2 doesn't kill it: a tie
    g.bump()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (w,) and o[2] == ("bf", 0)))
    _drive(g)
    assert g.objects[big].zone == "board" and g.objects[w].location == ("base", 0)
    assert g.objects[w].empowered


def test_units_cant_move_to_base_is_every_unit_and_from_here_only_that_battlefield(db):
    """Minotaur Reckoner: "Units can't move to base." stops every unit (it only stopped units at Reckoner's own
    location). Vilemaw's Lair: "Units can't move from here to base." stops only units at that battlefield.
    Recalls are not moves (CR 458.3)."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    put(g, db, 1, "Minotaur Reckoner", ("base", 1))
    a = put(g, db, 0, "Forecaster", ("bf", 0))
    b = put(g, db, 1, "Forecaster", ("bf", 1))
    assert not g.valid_destination(a, ("base", 0)) and not g.valid_destination(b, ("base", 1))
    g.do_recall(a)
    assert g.objects[a].location == ("base", 0)
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    g.objects[g.battlefields[0].uid].defn = _card(db, "Vilemaw's Lair")
    g.bump()
    a = put(g, db, 0, "Forecaster", ("bf", 0))
    b = put(g, db, 0, "Forecaster", ("bf", 1))
    assert not g.valid_destination(a, ("base", 0)) and g.valid_destination(b, ("base", 0))


def test_zhonyas_hourglass_saves_the_unit_its_controller_picks_when_two_die_together(db):
    """Zhonya's Hourglass: "The next time a friendly unit would die, kill this instead. Recall that unit exhausted."
    When two friendly units die at the same time its controller decides which death it replaces (CR 373); it always
    saved the first one in the engine's list. Facedown (Hidden) it has no text and saves nobody."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    z = put(g, db, 0, "Zhonya's Hourglass", ("base", 0))
    small = put(g, db, 0, "Forecaster", ("bf", 0))
    baron = put(g, db, 0, "Baron Nashor", ("bf", 0))
    g.do_kill([small, baron])
    d = g.run()
    assert d.kind == "order_replacement" and d.player == 0 and set(d.options) == {small, baron}
    g.choose(baron)
    g.run()
    assert g.objects[small].zone == "trash" and g.objects[z].zone == "trash"
    assert g.objects[baron].location == ("base", 0) and g.objects[baron].exhausted
    # one friendly death: no question, it is saved
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    z = put(g, db, 0, "Zhonya's Hourglass", ("base", 0))
    small = put(g, db, 0, "Forecaster", ("bf", 0))
    enemy = put(g, db, 1, "Forecaster", ("bf", 1))
    g.do_kill([small, enemy])
    assert g.objects[small].location == ("base", 0) and g.objects[enemy].zone == "trash"
    assert g.objects[z].zone == "trash"
    # hidden facedown it does nothing
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    g.set_bf_controller(0, 0)
    z = give(g, 0, "Zhonya's Hourglass", db)
    assert g.do_hide(0, z, ("bf", 0))
    small = put(g, db, 0, "Forecaster", ("bf", 0))
    g.do_kill([small])
    assert g.objects[small].zone == "trash" and g.objects[z].zone == "facedown"


def _smite_on(g, db, caster, unit):
    sm = give(g, caster, "Smite", db)
    c = Context(caster, sm)
    c.vars["t"] = unit
    next(i for i in _card(db, "Smite").abilities[0].code if type(i).__name__ == "DelayedPassive").run(g, c)
    return c


def test_the_dying_units_controller_picks_which_replacement_saves_it(db):
    """Smite ("If it would die this turn, banish it instead") on a unit whose controller has Zhonya's Hourglass: both
    replace the same death, its controller picks one (CR 372), and a replaced death is no longer a death, so the other
    doesn't apply. The engine applied Zhonya's (killing it) and then Smite's banish anyway."""
    for pick_zhonya in (True, False):
        g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
        _clear_bfs(g, db)
        z = put(g, db, 1, "Zhonya's Hourglass", ("base", 1))
        a = put(g, db, 1, "Forecaster", ("bf", 0))
        c = _smite_on(g, db, 0, a)
        g.do_deal([a], 5, c)
        d = g.run()
        assert d.kind == "order_replacement" and d.player == 1 and len(d.options) == 2
        want = "Zhonya" if pick_zhonya else "Smite"
        g.choose(next(o for o, l in zip(d.options, d.labels) if want in l))
        g.run()
        if pick_zhonya:
            assert g.objects[a].location == ("base", 1) and g.objects[z].zone == "trash"
        else:
            assert g.objects[a].zone == "banish" and g.objects[z].zone == "board"
    # Guardian Angel on the unit and Zhonya's: only the picked one is spent
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    z = put(g, db, 0, "Zhonya's Hourglass", ("base", 0))
    a = put(g, db, 0, "Forecaster", ("bf", 0))
    ga = put(g, db, 0, "Guardian Angel", ("bf", 0))
    g.do_attach(ga, a)
    g.bump()
    g.do_kill([a])
    d = g.run()
    assert d.kind == "order_replacement"
    g.choose(next(o for o, l in zip(d.options, d.labels) if "Guardian" in l))
    g.run()
    assert g.objects[a].location == ("base", 0) and g.objects[ga].zone == "trash" and g.objects[z].zone == "board"


def test_stun_does_not_exhaust_and_a_stunned_unit_cant_be_stunned_again(db):
    """CR 424.1.b: a stunned unit only deals no combat damage; stunning doesn't exhaust it (Vex, Apathetic adds "They
    can't move it this turn" for that reason). The engine exhausted it, so a ready unit stunned in the main phase
    could no longer move or pay exhaust costs. CR 424.1.a.1: stunning an already stunned unit does nothing, so "When
    you stun" triggers don't fire again."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    u = put(g, db, 0, "Forecaster", ("base", 0))
    stuns = []
    g.do_stun(u, Context(1, None))
    assert g.objects[u].stunned and not g.objects[u].exhausted
    d = g.run()
    assert any(o[0] == "move" and o[1] == (u,) for o in d.options)      # a stunned unit may still move
    orig = g.emit

    def spy(kind, **kw):
        if kind == "stun":
            stuns.append(kw.get("uid"))
        return orig(kind, **kw)
    g.emit = spy
    g.do_stun(u, Context(1, None))
    assert stuns == []
    # nothing stops readying a stunned unit either (it stayed exhausted when an effect readied it)
    g.objects[u].exhausted = True
    assert g.do_ready(u, Context(0, None)) and not g.objects[u].exhausted and g.objects[u].stunned


def test_heal_exhaust_and_recall_is_an_exhaust_action(db):
    """Zhonya's Hourglass / Guardian Angel / Soraka: "heal it, exhaust it, and recall it". Exhausting is the Exhaust
    action (CR 415), so "When I become exhausted" (Reckless Innovator, Riven, Broken Blade) triggers; the engine set
    the flag without the event."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    put(g, db, 0, "Zhonya's Hourglass", ("base", 0))
    r = put(g, db, 0, "Reckless Innovator", ("bf", 0))
    seen = []
    orig = g.emit

    def spy(kind, **kw):
        seen.append((kind, kw.get("uid")))
        return orig(kind, **kw)
    g.emit = spy
    g.do_kill([r])
    assert g.objects[r].location == ("base", 0) and g.objects[r].exhausted
    assert ("exhaust", r) in seen
    d = g.run()
    assert g.chain or (d is not None and d.kind != "action")      # its trigger is waiting (mode pick or on the chain)


def test_granted_vision_triggers_once_per_instance(db):
    """Forecaster: "Your Mechs have [Vision]" (it is a Mech itself); Gemcraft Seer: "[Vision] Other friendly units have
    [Vision]". Vision is a triggered ability ("When this is played, [Predict]", CR 817.1.b), so a granted Vision
    triggers too, once per instance (817.2). Only printed Vision triggered: Kai'Sa's Forecasters never predicted."""
    from riftsim.core.game import _granted_vision
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    f = put(g, db, 0, "Forecaster", ("base", 0))
    assert sum(1 for a in g.abilities(f) if a is _granted_vision()) == 1
    put(g, db, 0, "Gemcraft Seer", ("base", 0))
    assert sum(1 for a in g.abilities(f) if a is _granted_vision()) == 2       # Mech + "other friendly units"
    _, ab = next((u, a) for u in [f] for a in g.abilities(f) if a is _granted_vision())
    assert ab.matches(g, f, {"kind": "enter", "uid": f, "player": 0})
    # playing Forecaster from hand: Vision's Predict is offered
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    fh = give(g, 0, "Forecaster", db)
    _ready_runes(g, 0)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == fh))
    kinds = []
    _drive(g, pick=lambda d: kinds.append(d.kind) and None)
    assert "predict" in kinds


def test_granted_disarm_triggers_with_the_summed_value(db):
    """Clanging Sentry: "Your Mechs have [Disarm]." Disarm is an attack trigger (CR 831.1.d); a granted Disarm
    triggers too, once, with the summed value (831.1.d.1, 831.2: two Sentries give Disarm 2). Granted keywords were
    keyword flags only and never triggered."""
    from riftsim.core.scripts import disarm_ability, hunt_ability
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    s1 = put(g, db, 0, "Clanging Sentry", ("base", 0))
    s2 = put(g, db, 0, "Clanging Sentry", ("base", 0))
    assert g.keyword_value(s1, "disarm") == 2
    assert [a for a in g.abilities(s1) if getattr(a, "keyword", None) == "disarm"] == [disarm_ability()]
    enemy = put(g, db, 1, "Elnuk Herd", ("bf", 0))
    g.set_bf_controller(0, 1)
    g.bump()
    before = g.chars(enemy).might
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (s1,) and o[2] == ("bf", 0)))
    _drive(g, pick=lambda d: enemy if d.kind == "choose" and enemy in d.options else None,
           stop=lambda d: g.combat is not None and g.combat.get("step") == "damage")
    assert g.chars(enemy).might == before - 2
    # printed Hunt adds up with a granted one into one trigger (CR 823.2)
    gromp = put(g, db, 0, "Voracious Gromp", ("base", 0))
    assert [a for a in g.abilities(gromp) if getattr(a, "keyword", None) == "hunt"] == [hunt_ability()]
    assert g.keyword_value(gromp, "hunt") == 3


def test_predict_puts_the_kept_cards_back_in_the_order_the_player_picks(db):
    """CR 437.1.a: "the Predicting player looks at that many cards and Recycles any number of them before putting the
    rest back on top of their Main Deck in any order." The kept cards always went back in their old order (The
    Empyrean's "[Predict] equal to its Power cost", any Predict 2+)."""
    from riftsim.core import ops as O
    from riftsim.core.vm import Frame
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "vex_gloomist")])
    deck = g.players[0].deck
    a, b, c = deck[0], deck[1], deck[2]
    g.vm_frames.append(Frame([O.Predict(3)], Context(0, None)))
    d = g.run()
    assert d.kind == "predict"
    g.choose((b,))                                   # recycle the middle one
    d = g.run()
    assert d.kind == "predict_order" and set(d.options) == {(a, c), (c, a)}
    g.choose((c, a))
    g.run()
    assert deck[:2] == [c, a] and b not in deck[:2]


def test_an_attached_cards_printed_rules_text_is_inactive(db):
    # CR 135.4 / 722 example: Spinning Axe's [Temporary] doesn't trigger while it is attached, and its [Equip] can't be
    # activated again to move it; the keyword can still be seen (135.4.a). Effect-text abilities stay (Guardian Angel).
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    u = put(g, db, 0, "Stellacorn Herder", ("base", 0))
    put(g, db, 0, "Stellacorn Herder", ("base", 0))
    axe = put(g, db, 0, "Spinning Axe", ("base", 0))
    loose = put(g, db, 0, "Long Sword", ("base", 0))
    ga = put(g, db, 0, "Guardian Angel", ("base", 0))
    g.do_attach(axe, u)
    g.do_attach(ga, u)
    _ready_runes(g, 0)
    d = g.run()
    assert any(o[0] == "activate" and o[1] == loose for o in d.options)
    assert not any(o[0] == "activate" and o[1] in (axe, ga) for o in d.options)
    assert g.has_keyword(axe, "temporary") and not g.abilities(axe)
    assert any(getattr(a, "label", "") == "Guardian Angel" for a in g.abilities(ga))
    g.choose(("end_turn",))
    _drive(g, stop=lambda d: g.turn_player == 0 and g.phase == "main" and d.kind == "action" and not g.chain,
           pick=lambda d: ("end_turn",) if ("end_turn",) in d.options and not g.chain else None)
    assert g.objects[axe].zone == "board" and g.objects[axe].attached_to == u
    g.do_detach(axe) if hasattr(g, "do_detach") else g._detach_raw(axe)
    assert any(getattr(a, "keyword", None) == "temporary" for a in g.abilities(axe))


def test_weaponmaster_can_take_an_equipment_already_attached_to_another_unit(db):
    # CR 821.1.c: Weaponmaster reads the chosen Equipment's Equip cost even though its printed text is inactive while
    # attached (135.4), and moves it to the Weaponmaster unit.
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    other = put(g, db, 0, "Stellacorn Herder", ("base", 0))
    sword = put(g, db, 0, "Long Sword", ("base", 0))
    g.do_attach(sword, other)
    adept = give(g, 0, "Sentinel Adept", db)
    _ready_runes(g, 0)
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == adept))
    _drive(g, pick=lambda d: sword if sword in d.options else (True if True in d.options else None))
    assert g.objects[sword].attached_to == adept


def _set_rune_domains(g, p, doms):
    """Make p's runes exactly the given domains, all ready."""
    runes = g.players[p].runes
    assert len(runes) >= len(doms)
    for u in runes[len(doms):]:
        g.objects[u].exhausted = True
        g.objects[u].domain = "mind"          # no test card uses Mind; exhausted runes can still be recycled
    for u, d in zip(runes, doms):
        g.objects[u].domain = d
        g.objects[u].exhausted = False
    g.pending = None
    g.restruct()


def test_multi_domain_power_pips_take_any_of_the_cards_domains(db):
    # CR 135.2.e.6.c: Defiant Dance (Calm/Chaos, [1][C]) can be paid with Chaos power; Tibbers (Fury/Chaos, two split
    # pips) with two Fury, never Fury + Body.
    from riftsim.core import payment
    g = main_phase(db, [_deck(db, "irelia_blade_dancer"), _deck(db, "riven_exile")])
    dd = give(g, 0, "Defiant Dance", db)
    e, pw = g.card_cost(0, dd, "hand")
    assert (e, pw) == (1, ["calm|chaos"])
    _set_rune_domains(g, 0, ["chaos", "chaos"])
    assert g.can_pay(0, e, pw) and payment.plans(g, 0, e, pw)
    _set_rune_domains(g, 0, ["body", "body"])
    assert not g.can_pay(0, e, pw) and not payment.plans(g, 0, e, pw)
    tib = give(g, 0, "Tibbers, Annie", db)
    e, pw = g.card_cost(0, tib, "hand")
    assert pw == ["fury|chaos", "fury|chaos"]
    assert g.can_pay(0, 0, pw) is False
    _set_rune_domains(g, 0, ["fury", "fury"])
    assert g.can_pay(0, 0, pw) and payment.plans(g, 0, 0, pw)
    _set_rune_domains(g, 0, ["fury", "body"])
    assert not g.can_pay(0, 0, pw)
    assert payment.own_power(["fury", "chaos"]) == "fury|chaos" and payment.own_power([]) == "any"


def _enemy_items(g, src, target_sets):
    from riftsim.core.objects import ChainItem
    from riftsim.core.vm import Context
    items = []
    for i, tgts in enumerate(target_sets):
        it = ChainItem(900 + i, "ability", 1, uid=src, label=f"ability {i}")
        it.cost, it.finalized, it.ctx, it.code = {"energy": 0, "power": []}, True, Context(1, src), []
        for k, t in enumerate(tgts):
            it.ctx.vars[f"t{k}"] = t
        it.ctx.vars["__targets"] = [(f"t{k}", None) for k in range(len(tgts))]
        g.chain.append(it)
        items.append(it)
    g.priority = 0
    return items


def test_repulse_counters_an_enemy_item_choosing_only_that_friendly_unit(db):
    """Repulse (Master Yi and Sett sideboards): "Choose a friendly unit at a battlefield. Counter an enemy spell or ability that
    chooses it and no other friendly unit." It was unscripted. An item choosing two of my units can't be countered."""
    def setup():
        g = _fresh(db, "master_yi_wuju")
        mine = put(g, db, 0, "Forecaster", ("bf", 0))
        other = put(g, db, 0, "Forecaster", ("bf", 0), exclude=(mine,))
        src = put(g, db, 1, "Forecaster", ("base", 1))
        return g, mine, other, src
    g, mine, other, src = setup()
    items = _enemy_items(g, src, ((mine, other), (mine,)))   # older item chooses two of my units, newer one only `mine`
    _cast(g, db, 0, "Repulse", lambda d: mine if d.kind == "choose" and mine in d.options
          else (src if d.kind == "choose" and src in d.options else None))
    assert items[1].countered and not items[0].countered
    # with only the item that chooses both of my units on the chain, Repulse can't be played
    g, mine, other, src = setup()
    _enemy_items(g, src, ((mine, other),))
    rp = give(g, 0, "Repulse", db)
    _ready_runes(g, 0)
    d = g.run()
    assert d.player == 0 and not any(o[0] == "play" and o[1] == rp for o in d.options)


def test_a_cost_at_the_start_of_a_trigger_is_paid_as_it_is_finalized(db):
    """CR 383.3.b: "Recycle me to ready your runes" (Ekko, Recurrent, the rule's own example), "banish a card from any
    trash to ..." (Gust Monk) and "exhaust me to draw 1" (Titanic Shrine) are base costs paid as the trigger is
    finalized, before anyone can respond. They were paid on resolution, so a response could stop the cost."""
    g = _fresh(db)
    ek = put(g, db, 0, "Ekko, Recurrent", ("base", 0))
    g.do_kill([ek], Context(0))
    for _ in range(10):                       # run until the Deathknell is a finalized chain item
        d = g.run()
        if g.chain and all(it.finalized for it in g.chain):
            break
        g.choose(d.options[0])
    assert g.chain and g.objects[ek].zone == "deck"          # recycled before the Deathknell resolves
    # Gust Monk with every trash empty: its trigger can't be finalized (no card to banish)
    g = _fresh(db, "irelia_blade_dancer")
    for p in g.players:
        for u in list(p.trash):
            g.objects[u].zone = "banish"
            p.trash.remove(u)
            p.banish.append(u) if hasattr(p, "banish") else None
    g.restruct()
    put(g, db, 0, "Forecaster", ("base", 0))
    gm = give(g, 0, "Gust Monk", db)
    _ready_runes(g, 0)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == gm))
    _drive(g, pick=lambda d: True if d.kind == "additional_cost" else None)
    assert not any("Assault" in str(m.value) or m.kind == "keyword" and m.value[0] == "assault"
                   for o in g.objects.values() for m in o.mods)
    assert any(e["kind"] == "trigger_declined" for e in g.events)


def _nocturne_on_top(g, db, p, at=0):
    u = g.players[p].deck[at]
    g.objects[u].defn = next(c for c in db if c.name == "Nocturne, Horrifying")
    g.restruct()
    return u


def test_nocturne_seen_by_a_look_is_played_where_his_owner_chooses(db):
    # Errata: "As you look at or reveal me from the top of your deck, you may banish me. If you do, you may play me
    # for [A]." He is played like any unit (CR 355.2.a): to base or a battlefield his owner controls, not always base.
    from riftsim.core.vm import Frame, compile_effect
    from riftsim.core import ops as O
    g = main_phase(db, [_deck(db, "kennen_tempest"), _deck(db, "riven_exile")])
    _ready_runes(g, 0)
    g.set_bf_controller(0, 0)
    noc = _nocturne_on_top(g, db, 0, at=1)
    g.vm_frames.append(Frame(compile_effect([O.Look(3, out="looked")]), Context(0, None)))
    seen = []

    def pick(d):
        if d.kind == "seen_from_deck":
            seen.append(d.player); return "banish_play"
        if d.kind == "choose_location":
            assert ("bf", 0) in d.options and ("base", 0) in d.options
            return ("bf", 0)
    _drive(g, pick)
    assert seen == [0]
    assert g.objects[noc].zone == "board" and g.objects[noc].place == ("bf", 0)


def test_nocturne_revealed_from_the_top_is_offered_to_his_owner(db):
    # "or reveal": Blind Fury makes the opponent reveal their top card; Nocturne's owner may banish and play him, and
    # Blind Fury then has nothing of theirs to banish and play.
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "kennen_tempest")])
    _set_runes(g, db, 1, [("chaos", False)] * 2)
    noc = _nocturne_on_top(g, db, 1)
    seen = []

    def pick(d):
        if d.kind == "seen_from_deck":
            seen.append(d.player); return "banish_play"
    _cast_with(g, db, 0, "Blind Fury", [("fury", False)] * 6, pick)
    assert seen == [1]
    assert g.objects[noc].zone == "board" and g.objects[noc].controller == 1


def test_dazzling_aurora_reveals_past_a_banished_nocturne(db):
    # Reveal until a unit: a Nocturne banished as he is revealed was not revealed, so Aurora goes on to the next unit.
    g = main_phase(db, [_deck(db, "kennen_tempest"), _deck(db, "riven_exile")])
    _ready_runes(g, 0)
    put(g, db, 0, "Dazzling Aurora", ("base", 0))
    deck = g.players[0].deck
    noc = _nocturne_on_top(g, db, 0, at=0)
    nxt = next(u for u in deck[1:] if g.objects[u].base_defn().is_unit)
    settle(g)
    seen = []

    def pick(d):
        if d.kind == "seen_from_deck":
            seen.append(d.info["uid"]); return "banish"
    g.choose(("end_turn",))
    _drive(g, pick, stop=lambda d: g.turn_player == 1)
    assert seen == [noc] and g.objects[noc].zone == "banish"
    assert g.objects[nxt].zone == "board"


def test_riven_spend_my_buff_to_stun_picks_the_unit_as_the_mode_is_chosen(db):
    """Riven, Broken Blade: "When I become exhausted, choose one ... — Spend my buff to [Stun] an enemy unit."
    "[do X] to [do Y]": X is a cost, the enemy unit in Y is a target (CR 355.10.c.1), chosen with the mode as the
    trigger goes on the chain (355.5), so the opponent can answer it (Not So Fast counters abilities that choose a
    friendly unit). It was chosen at resolution, after the buff was spent."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    rv = put(g, db, 0, "Riven, Broken Blade", ("base", 0))
    g.objects[rv].buffs = 1
    foe = put(g, db, 1, "Stellacorn Herder", ("base", 1))
    put(g, db, 1, "Stellacorn Herder", ("base", 1))         # two enemy units: the pick is a real decision
    g.restruct()
    g.do_exhaust(rv, Context(0, None))
    seen = {}

    def pick(d):
        if d.kind == "mode":
            return next(o for o, lab in zip(d.options, d.labels) if "Stun" in lab)
        if d.kind == "choose" and foe in d.options:
            seen["at"] = "finalize" if not any(it.finalized for it in g.chain if it.uid == rv) else "resolution"
            seen["buffs"] = g.objects[rv].buffs
            return foe
    _drive(g, pick)
    assert seen == {"at": "finalize", "buffs": 1}
    assert g.objects[foe].stunned and g.objects[rv].buffs == 0


def test_bedeviling_stranger_chooses_the_enemy_unit_as_the_trigger_goes_on_the_chain(db):
    """Bedeviling Stranger: "When you play me, choose a battlefield. If there are 4 or more units there, you may return
    an enemy unit there to its owner's hand." The enemy unit is a target (CR 355.10, 355.12): chosen with the
    battlefield as the trigger is finalized, not on resolution."""
    g = main_phase(db, [_deck(db, "kennen_tempest"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    put(g, db, 0, "Traveling Merchant", ("bf", 0)); put(g, db, 0, "Traveling Merchant", ("bf", 0))
    a = put(g, db, 1, "Stellacorn Herder", ("bf", 0)); b = put(g, db, 1, "Stellacorn Herder", ("bf", 0))
    seen = {}

    def pick(d):
        if d.kind == "choose_location":
            return ("bf", 0) if ("bf", 0) in d.options else None
        if d.kind == "choose_many" and (a,) in d.options:        # up to one enemy unit there
            seen["finalized"] = any(it.finalized for it in g.chain if it.kind == "trigger")
            return (a,)
        if d.kind in ("yesno", "may"):
            return True if True in d.options else d.options[0]
    _cast(g, db, 0, "Bedeviling Stranger", pick)
    assert seen == {"finalized": False}
    assert g.objects[a].zone == "hand" and g.objects[b].zone == "board"


def test_fiora_victorious_layers_are_reapplied_until_nothing_changes(db):
    """Fiora, Victorious (4 [M]): "While I'm [Mighty], I have [Deflect], [Ganking], and [Shield]." Layers are applied
    again until nothing changes (CR 478.3): a defender with Hunting Blind's [Shield 2] is 6 [M], so Mighty, so she
    gains Deflect and Shield too (7 [M]). Her own condition only saw her printed Might and buffs. Without Shield
    from elsewhere she stays 4 [M] with none of them (CR 478.4 example)."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    f = put(g, db, 0, "Fiora, Victorious", ("base", 0))

    def state():
        g.restruct()
        ch = g.chars(f)
        return ch.might, ch.kw("deflect"), ch.kw("shield"), bool(ch.keywords.get("ganking"))
    g.objects[f].designation = "defender"
    assert state() == (4, 0, 0, False)
    g.objects[f].buffs = 1
    assert state() == (6, 1, 1, True)              # the CR 478.4 example: 5 [M], then Shield while defending
    g.objects[f].buffs = 0
    put(g, db, 0, "Hunting Blind", ("base", 0))
    assert state() == (7, 1, 3, True)
    g.objects[f].designation = None
    assert state() == (4, 0, 2, False)             # Hunting Blind's Shield only adds Might while defending


def test_a_unit_becomes_mighty_whatever_raises_its_might(db):
    """CR 709: a unit becomes Mighty when its Might goes from under 5 to 5 or more, whatever the cause. Only mods and
    buffs announced it, so [Assault] as a unit attacks, a static (Hunting Blind's Shield while defending) or a -[M]
    effect expiring never triggered Fiora, Worthy ("When a unit you control becomes [Mighty], you may pay [Order] to
    ready it")."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    put(g, db, 0, "Fiora, Worthy", ("base", 0))
    u = put(g, db, 0, "Fiora, Worthy", ("bf", 0))             # 3 [M]
    g.add_mod(u, "keyword", ("assault", 2), duration="turn")
    seen = []
    orig = g.emit

    def spy(kind, **kw):
        if kind == "becomes_mighty":
            seen.append(kw.get("uid"))
        return orig(kind, **kw)
    g.emit = spy
    g._cleanup_once()
    assert seen == []                                          # 3 [M] at rest
    g.objects[u].designation = "attacker"
    g.bump()
    g._cleanup_once()
    assert seen == [u]                                         # 5 [M] while attacking: becomes Mighty
    g._cleanup_once()
    assert seen == [u]                                         # already Mighty: no second event
    g.objects[u].designation = None
    g.bump()
    g._cleanup_once()
    g.objects[u].designation = "attacker"
    g.bump()
    g._cleanup_once()
    assert seen == [u, u]


def test_a_deflect_target_needs_the_tax_on_top_of_the_cost(db):
    """CR 809.1.c / 355.16: Deflect adds [A] to the cost of a spell choosing that unit, and no choice may make the
    costs unpayable. The check only asked whether the tax alone was payable: with one Fury rune, Hextech Ray ([1] and
    Fury) could choose Vex, Apathetic ([Deflect]), then failed to pay and went to the trash with no effect."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    _set_runes(g, db, 0, [("fury", False)])
    vx = put(g, db, 1, "Vex, Apathetic", ("bf", 0))
    hr = give(g, 0, "Hextech Ray", db)
    d = g.run()
    assert ("play", hr) not in d.options                   # Vex is the only target and the tax can't be paid too
    other = put(g, db, 1, "Stellacorn Herder", ("bf", 1))
    g.pending = None
    d = g.run()
    assert ("play", hr) in d.options
    offered = []

    def pick(d):
        if d.kind == "choose":
            offered.extend(d.options)
    g.choose(("play", hr))
    _drive(g, pick)
    assert vx not in offered and g.objects[vx].damage == 0
    assert g.objects[hr].zone == "trash" and (g.objects[other].zone != "board" or g.objects[other].damage == 3)
    _set_runes(g, db, 0, [("fury", False), ("fury", False)])  # cost and tax both payable: Vex can be chosen
    hr2 = give(g, 0, "Hextech Ray", db)
    g.pending = None
    d = g.run()
    g.choose(("play", hr2))
    _drive(g, lambda d: vx if d.kind == "choose" and vx in d.options else None)
    assert g.objects[vx].damage == 3


# ----------------------------------------------------------------------------- 2026-11-18 00:20 run: Bonus Damage
def test_bonus_damage_is_added_once_to_the_amount_a_split_divides(db):
    # CR 715.3: with Annie, Fiery ("Your spells and abilities deal 1 Bonus Damage"), Scorched Earth's 5 damage split
    # becomes 6 damage to split, and it can now choose 6 units (355.14.c). Each part of the split used to get the bonus
    # again (5 split three ways dealt 8).
    g = _fresh(db)
    put(g, db, 0, "Annie, Fiery", ("base", 0))
    bf = ("bf", g.battlefields[0].idx)
    foes = []
    for _ in range(3):
        foes.append(put(g, db, 1, "Mountain Drake", bf, exclude=foes))
    seen = {}

    def pick(d):
        if d.kind == "choose_location":
            return bf if bf in d.options else None
        if d.kind == "choose_many":
            seen["cap"] = max(len(o) for o in d.options)
            return next(o for o in d.options if set(o) == set(foes))
        if d.kind == "split_damage":
            seen["plans"] = d.options
            return next(o for o in d.options if tuple(o) == (2, 2, 2))
        return None
    _cast_with(g, db, 0, "Scorched Earth", [("fury", False)] * 5, pick)
    assert all(sum(p) == 6 for p in seen["plans"])
    from riftsim.core import ops as O
    assert O.split_cap(5)(g, Context(0, g.players[0].deck[0])) == 6       # up to 6 targets with Annie
    assert sorted(g.objects[u].damage for u in foes) == [2, 2, 2]


def test_no_bonus_damage_when_no_damage_is_dealt(db):
    # CR 715.4: a Deal of 0 (a 0-Might unit fighting, "deal 1 for each ..." with none) deals nothing, so Annie, Fiery
    # and Void Gate add nothing to it.
    g = _fresh(db)
    put(g, db, 0, "Annie, Fiery", ("base", 0))
    foe = put(g, db, 1, "Mountain Drake", ("bf", g.battlefields[0].idx))
    g.do_deal([foe], 0, Context(0, g.players[0].deck[0]))
    assert g.objects[foe].damage == 0
    g.do_deal([foe], 1, Context(0, g.players[0].deck[0]))
    assert g.objects[foe].damage == 2


# ----------------------------------------------------------------------------- 2026-11-18 05:20 run
def _fiora_attack(db, foes, change):
    """Fiora, Peerless (4 [M]) attacks bf 0 into `foes` enemy units; `change(g, enemies)` runs while her trigger waits
    on the chain. Returns her highest Might seen during the combat."""
    g = _fresh(db)
    fi = put(g, db, 0, "Fiora, Peerless", ("base", 0))
    bf = ("bf", g.battlefields[0].idx)
    enemies = []
    for _ in range(foes):
        enemies.append(put(g, db, 1, "Mountain Drake", bf, exclude=enemies))
    base = g.chars(fi).might
    seen = {"max": base, "changed": False}
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (fi,) and o[2] == bf))

    def pick(d):
        if g.combat is not None and g.objects[fi].zone == "board":
            seen["max"] = max(seen["max"], g.chars(fi).might)
        if not seen["changed"] and any(it.uid == fi or getattr(it, "source", None) == fi for it in g.chain):
            seen["changed"] = True
            change(g, enemies)
            return "rerun"
        return None
    _drive(g, pick=pick)
    return base, seen


def test_fiora_peerless_checks_one_on_one_as_she_attacks(db):
    # "When I attack or defend one on one, double my Might this combat." One on one is the trigger condition (CR 383.2.a,
    # 740.2.b), checked as she attacks; the hand script re-checked it on resolution. A unit joining the fight before the
    # trigger resolves doesn't stop the doubling, and killing one of two defenders in response doesn't start it.
    def add_enemy(g, enemies):
        put(g, db, 1, "Mountain Drake", g.objects[enemies[0]].location, exclude=enemies)
    base, seen = _fiora_attack(db, 1, add_enemy)
    assert seen["changed"] and seen["max"] == 2 * base

    def kill_one(g, enemies):
        g.do_kill([enemies[1]], Context(1))
    base, seen = _fiora_attack(db, 2, kill_one)
    assert not seen["changed"] and seen["max"] == base


# ----------------------------------------------------------------------------- 2026-11-18 10:20 run
def test_hidden_facebreaker_needs_its_targets_at_its_battlefield(db):
    # CR 811.1.d.2: a spell played from facedown chooses its targets at that battlefield "unless it explicitly restricts
    # targeting in such a way that makes this impossible"; with no legal target there it can't be played (811.1.d).
    # Facebreaker ("Stun a friendly unit and an enemy unit at the same battlefield") was free to pick at any battlefield
    # when its own battlefield had no friendly unit facing an enemy, because any selector condition counted as such a
    # restriction. Only "at another location" conditions (Tideturner, Evelynn, Resonating Strike) do.
    for enemy_here in (False, True):
        g = _fresh(db)
        g.set_bf_controller(0, 0)
        mine = put(g, db, 0, "Mountain Drake", ("bf", 0))
        put(g, db, 0, "Mountain Drake", ("bf", 1), exclude=[mine])
        foe_there = put(g, db, 1, "Mountain Drake", ("bf", 1))
        foe_here = put(g, db, 1, "Mountain Drake", ("bf", 0), exclude=[foe_there]) if enemy_here else None
        fb = give(g, 0, "Facebreaker", db)
        assert g.do_hide(0, fb, ("bf", 0))
        g.objects[fb].facedown_turn = g.turn - 1
        _ready_runes(g, 0)
        g.restruct()
        offered = ("play", fb) in g.legal_actions(0)
        assert offered == enemy_here
        if enemy_here:
            g.pending = None
            g.run()
            g.choose(("play", fb))
            _drive(g)
            assert g.objects[mine].stunned and g.objects[foe_here].stunned and not g.objects[foe_there].stunned


def test_hidden_tideturner_still_swaps_with_a_unit_elsewhere(db):
    # 811.1.d.3 example: Tideturner's "a unit you control at another location" can never be met at its battlefield,
    # so it chooses freely when played from facedown.
    g = _fresh(db)
    g.set_bf_controller(0, 0)
    tt = give(g, 0, "Tideturner", db)
    other = put(g, db, 0, "Mountain Drake", ("base", 0))
    assert g.do_hide(0, tt, ("bf", 0))
    g.objects[tt].facedown_turn = g.turn - 1
    _ready_runes(g, 0)
    g.restruct()
    g.pending = None
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == tt))
    _drive(g, pick=lambda d: other if d.kind == "choose" and other in d.options
           else (True if d.kind == "yesno" else None))
    assert g.objects[tt].location == ("base", 0) and g.objects[other].location == ("bf", 0)


# ----------------------------------------------------------------------------- 2026-11-18 15:20 run
def test_when_you_choose_me_needs_its_controller_to_choose(db):
    # Irelia, Fervent ("When you choose or ready me, give me +1 [M] this turn"; Master Yi and Irelia decks) and Jae Medarda
    # ("When you choose me with a spell, draw 1") triggered when an opponent chose them: an enemy Discipline gave
    # Irelia +3. "You" is the unit's controller (and Jae's needs a spell).
    for owner in (0, 1):
        g = _fresh(db)
        ire = put(g, db, owner, "Irelia, Fervent", ("base", owner))
        jae = put(g, db, owner, "Jae Medarda", ("base", owner), exclude=[ire])
        base_m = g.chars(ire).might
        hand = len(g.players[owner].hand)
        for t in (ire, jae):
            _cast_with(g, db, 0, "Discipline", [("calm", False)] * 4,
                       lambda d, t=t: t if d.kind == "choose" and t in d.options else None)
        mine = owner == 0
        assert g.chars(ire).might == base_m + 2 + (1 if mine else 0), owner
        # P0 draws 1 per Discipline; Jae's owner draws 1 more only when it's P0's own Jae
        assert len(g.players[owner].hand) - hand == (2 + 1 if mine else 0), owner


# ----------------------------------------------------------------------------- 2026-11-18 20:20 run
def test_when_you_stun_an_enemy_unit_reads_who_stunned(db):
    # Eclipse Herald ("When you stun an enemy unit, ready me and give me +1 [M] this turn") and Leona, Radiant Dawn read
    # the stunned unit's controller as "you": stunning an enemy never triggered them, an enemy stunning your unit did.
    from riftsim.core import ops as O
    for stunner, victim_side, want in ((0, 1, True), (1, 0, False), (0, 0, False)):
        g = _fresh(db)
        eh = put(g, db, 0, "Eclipse Herald", ("base", 0))
        g.objects[eh].exhausted = True
        victim = put(g, db, victim_side, "Mountain Drake", ("base", victim_side), exclude=[eh])
        m = g.chars(eh).might
        O.Stun(lambda g, c: [victim]).run(g, Context(stunner, None))
        settle(g)
        assert g.objects[victim].stunned
        assert (g.chars(eh).might == m + 1 and not g.objects[eh].exhausted) == want, (stunner, victim_side)


def test_one_or_more_stuns_trigger_once_per_stun(db):
    # Leona, Radiant Dawn: "When you stun one or more enemy units, buff a friendly unit." Two units stunned by one
    # instruction trigger it once; each stun was its own trigger.
    from riftsim.core import ops as O
    leona = next(c for c in db if c.name == "Leona, Radiant Dawn")
    ab = next(a for a in leona.abilities if type(a).__name__ == "Triggered")
    g = _fresh(db)
    me = put(g, db, 0, "Mountain Drake", ("base", 0))
    g.objects[me].defn = leona
    foes = [put(g, db, 1, "Mountain Drake", ("base", 1))]
    foes.append(put(g, db, 1, "Mountain Drake", ("base", 1), exclude=foes))
    seen = []
    orig = g.emit

    def spy(kind, **kw):
        if kind == "stun":
            seen.append(ab.matches(g, me, dict(kw, kind=kind)))
        return orig(kind, **kw)
    g.emit = spy
    O.Stun(lambda g, c: list(foes)).run(g, Context(0, None))
    assert seen == [True, False]


# ----------------------------------------------------------------------------- 2026-11-19 00:20 run
def test_akshan_gone_before_his_trigger_resolves_takes_no_control(db):
    # CR 359.3 example: "If Akshan leaves the board in reaction to his play effect, the delayed passive ability 'You
    # control it until I leave the board' will not be generated. You will not gain control of the targeted gear even
    # for a moment." The script still handed the gear over, for good (no duration to end it).
    g = _fresh(db)
    ak = put(g, db, 0, "Akshan, Mischievous", ("base", 0))
    blade = put(g, db, 1, "Doran's Blade", ("base", 1))
    g.emit("play", uid=ak, player=0, card_type="unit", paid={"add": True}, ctx=Context(0, ak))
    g.dirty = True
    g.pending = None
    killed = []

    def pick(d):
        if d.kind == "choose" and blade in d.options:
            return blade
        if not killed and g.chain and any(it.uid == ak for it in g.chain if it.finalized):
            killed.append(1)
            g.do_kill([ak], Context(1))
            return "rerun"
        return None
    _drive(g, pick=pick)
    assert killed and g.objects[ak].zone == "trash"
    assert g.objects[blade].controller == 1 and g.objects[blade].location == ("base", 1)
    assert g.objects[blade].attached_to is None


def test_imperial_decree_does_not_kill_a_unit_that_left_and_came_back(db):
    # CR 124: a unit returned to hand and played again is a new object. Imperial Decree's "When any unit takes damage
    # this turn, kill it" means the damaged object; if it was bounced and replayed with the trigger on the chain, the
    # new unit lives. A unit that stayed on the board is still killed.
    for replay in (True, False):
        g = main_phase(db, [_deck(db, "viktor_herald"), _deck(db, "riven_exile")])
        foe = put(g, db, 1, "Mountain Drake", ("bf", 1))
        sp = give(g, 0, "Imperial Decree", db)
        _ready_runes(g, 0)
        g.run()
        g.choose(("play", sp))
        _drive(g)
        g.do_deal([foe], 1, Context(0, None))
        g.dirty, g.pending = True, None
        done = []

        def pick(d):
            if g.chain and not done:
                done.append(1)
                assert g.chain[-1].label.startswith("Imperial Decree")
                if replay:
                    o = g.objects[foe]
                    g._to_zone(o, "hand")
                    g._to_zone(o, "board", location=("bf", 1), controller=1)
                    g.restruct()
                return "rerun"
        _drive(g, pick=pick)
        assert done
        assert g.objects[foe].zone == ("board" if replay else "trash")


# ----------------------------------------------------------------------------- 2026-11-19 10:20 run
def test_hidden_play_effect_mistargets_when_its_unit_left_the_board(db):
    # CR 811.1.d.3.a: a play effect of a permanent played from facedown reads where it was played from its source. If
    # the unit is no longer on the board when the effect resolves, it mistargets. Kennen, Keeper of Balance (Azir and
    # Viktor decks) played from facedown, pays [2] to stun an enemy there; killed in response, the stun does nothing.
    for kill in (False, True):
        g = _fresh(db)
        g.set_bf_controller(0, 0)
        k = give(g, 0, "Kennen, Keeper of Balance", db)
        put(g, db, 0, "Mountain Drake", ("bf", 0))
        foe = put(g, db, 1, "Mountain Drake", ("bf", 0))
        assert g.do_hide(0, k, ("bf", 0))
        g.objects[k].facedown_turn = g.turn - 1
        for _ in range(4):
            g.do_channel(0, 1)
        _ready_runes(g, 0)
        g.restruct()
        g.pending = None
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == k))
        done = []

        def pick(d):
            if d.kind == "choose" and foe in d.options:
                return foe
            if d.kind == "yesno":
                return True
            if kill and not done and any(it.uid == k and it.kind == "trigger" for it in g.chain):
                done.append(1)
                g.do_kill([k], Context(1, None))
                return "rerun"
        _drive(g, pick=pick)
        assert done or not kill
        assert g.objects[foe].stunned is (not kill)


# ----------------------------------------------------------------------------- 2026-11-19 15:20 run
def test_attached_gear_moves_with_its_unit(db):
    # CR 719.3.a: when the top-most card changes locations, its attached cards go with it. An equipped unit moved to a
    # battlefield left its Equipment in base, so Orianna, Exquisite ("I don't deal combat damage unless there's a
    # friendly gear here", Irelia deck) dealt none beside an equipped unit. Recalls and deaths follow the unit too.
    g = _fresh(db)
    ori = put(g, db, 0, "Orianna, Exquisite", ("bf", 0))
    u = put(g, db, 0, "Mountain Drake", ("base", 0), exclude=[ori])
    sword = put(g, db, 0, "Long Sword", ("base", 0), exclude=[ori, u])
    g.do_attach(sword, u, Context(0, None))
    assert g.no_combat_damage(ori)
    g.do_move([u], ("bf", 0), Context(0, None))
    assert g.objects[sword].location == ("bf", 0)
    assert not g.no_combat_damage(ori)
    g.do_recall(u, Context(0, None))
    assert g.objects[sword].location == ("base", 0) and g.no_combat_damage(ori)
    g.do_move([u], ("bf", 0), Context(0, None))
    g.do_kill([u], Context(1, None))
    # CR 436.4.b: it detaches where the unit last was; the cleanup recalls gear at a battlefield (436.4.a)
    assert g.objects[sword].attached_to is None and g.objects[sword].location == ("bf", 0)


# ----------------------------------------------------------------------------- 2026-11-19 20:20 run
def test_units_named_as_the_source_deal_unit_damage_not_spell_damage(db):
    # CR 418.6.b.3: "They deal damage equal to their Mights to each other" (Challenge; Rampage in the Sett and Master Yi
    # decks) is dealt by the chosen units, not by the spell. Unyielding Spirit ("Prevent all spell and ability damage
    # this turn", Master Yi deck) prevented it, and Annie's "Your spells and abilities deal 1 Bonus Damage" added to it.
    # A spell's own Deal is still prevented.
    for spirit in (False, True):
        g = _fresh(db)
        mine = put(g, db, 0, "Mountain Drake", ("bf", 0))
        foe = put(g, db, 1, "Stellacorn Herder", ("bf", 0))
        put(g, db, 0, "Annie, Fiery", ("base", 0), exclude=[mine])
        small = g.chars(foe).might
        if spirit:
            _cast_with(g, db, 0, "Unyielding Spirit", [("body", False)] * 2, None)
        order = [mine, foe]
        _cast_with(g, db, 0, "Challenge", [("body", False)] * 3,
                   lambda d: order.pop(0) if d.kind == "choose" and order and order[0] in d.options else None)
        assert g.objects[mine].damage == small and g.objects[foe].zone == "trash", spirit   # no prevention, no bonus
        if spirit:
            g.do_deal([mine], 2, Context(1, None))     # a spell or ability's own damage: prevented
            assert g.objects[mine].damage == small


# ----------------------------------------------------------------------------- 2026-11-20 00:20 run
def test_delayed_it_does_not_follow_a_unit_that_left_and_came_back(db):
    # CR 124: Noxian Guillotine ("Choose a unit. Kill it the next time it takes damage this turn") refers to the chosen
    # object. Returned to hand and played again, it is a new object: damage no longer kills it. The same unit, still on
    # the board, is killed.
    for replay in (False, True):
        g = _fresh(db)
        foe = put(g, db, 1, "Mountain Drake", ("bf", 0))
        _cast_with(g, db, 0, "Noxian Guillotine, Darius", [("fury", False)] * 4,
                   lambda d: foe if d.kind == "choose" and foe in d.options else None)
        assert g.objects[foe].zone == "board" and g.delayed
        if replay:
            o = g.objects[foe]
            g._to_zone(o, "hand")
            g._to_zone(o, "board", location=("bf", 0), controller=1)
            g.restruct()
        g.do_deal([foe], 1, Context(0, None))
        g.dirty, g.pending = True, None
        _drive(g)
        assert g.objects[foe].zone == ("board" if replay else "trash"), replay


# ----------------------------------------------------------------------------- 2026-11-20 05:20 run
def test_not_so_fast_ignores_a_target_that_left_the_board_and_came_back(db):
    # CR 359.3.e.9.a: a finalized item still "chooses" a mistargeted unit that is on the board, but not one that changed
    # to or from a non-board zone. Not So Fast (Riven, Irelia, Akali, Master Yi decks: "Counter an enemy spell or ability
    # that chooses a friendly unit or gear") could answer Hextech Ray after its target was returned and played again.
    from riftsim.core.selectors import Sel
    nsf_defn = _card(db, "Not So Fast")
    choose = next(i for a in nsf_defn.abilities for i in (a.target_code or []) if isinstance(getattr(i, "sel", None), Sel))
    for how in ("stay", "moved", "replayed"):
        g = _fresh(db)
        foe = put(g, db, 1, "Mountain Drake", ("bf", 0))
        nsf = give(g, 1, "Not So Fast", db)
        give(g, 0, "Hextech Ray", db)
        _set_runes(g, db, 0, [("fury", False)] * 3)
        g.pending = None
        d = g.run()
        ray = next(o for o in d.options if o[0] == "play" and g.objects[o[1]].defn.name == "Hextech Ray")[1]
        g.choose(("play", ray))
        _drive(g, pick=lambda d: foe if d.kind == "choose" and foe in d.options else None,
               stop=lambda d: any(it.uid == ray and it.finalized for it in g.chain))
        o = g.objects[foe]
        if how == "moved":
            g.do_move([foe], ("base", 1), Context(1, None))      # mistargeted, still on the board: still chosen
        elif how == "replayed":
            g._to_zone(o, "hand")
            g._to_zone(o, "board", location=("bf", 0), controller=1)
            g.restruct()
        offered = ray in choose.sel.candidates(g, Context(1, nsf))
        assert offered is (how != "replayed"), how


def test_a_unit_with_tank_and_backline_is_assigned_first_or_last_at_the_assigners_pick(db):
    """CR 467.2.c.8 example: Caitlyn, Patrolling (Backline) given Tank, with two units without abilities. The
    assigner fulfils one of her requirements: damage to her first (Tank) or last (Backline), never in between.
    Tank always won, so the Backline option was never offered. 467.2.c.9: two such units are picked separately."""
    g = main_phase(db, [_deck(db, "vex_gloomist"), _deck(db, "riven_exile")])
    bf = ("bf", 0)
    cait = put(g, db, 1, "Caitlyn, Patrolling", bf)
    a = put(g, db, 1, "Stellacorn Herder", bf, exclude=(cait,))
    b = put(g, db, 1, "Stellacorn Herder", bf, exclude=(cait, a))
    g.add_mod(cait, "keyword", ("tank", True), duration="turn")
    g.restruct()
    assert g.chars(cait).keywords.get("tank") and g.chars(cait).keywords.get("backline")
    nc, na = g._lethal_need(cait, 20, 0), g._lethal_need(a, 20, 0)
    plans = set(g._damage_plans([cait, a, b], 2, 0))
    assert (2, 0, 0) in plans                       # Tank: Caitlyn first
    assert (0, 2, 0) in plans and (0, 0, 2) in plans   # Backline: the others first
    total = nc + na + 1                             # Caitlyn lethal, then one unit short: Tank order
    plans = set(g._damage_plans([cait, a, b], total, 0))
    assert (nc, na, 1) in plans
    total = na + 1                                  # in between (one other unit lethal, then Caitlyn) is never legal
    plans = set(g._damage_plans([cait, a, b], total, 0))
    assert (1, na, 0) not in plans and (0, na, 1) in plans
    # two Caitlyns with Tank and one plain unit: both may be dealt first (467.2.c.9 example)
    c2 = put(g, db, 1, "Caitlyn, Patrolling", bf, exclude=(cait, a, b))
    g.add_mod(c2, "keyword", ("tank", True), duration="turn")
    g.restruct()
    plans = set(g._damage_plans([cait, c2, a], nc + nc, 0))
    assert {(nc, nc, 0), (nc, 0, na), (0, nc, na)} <= plans          # each Caitlyn picks Tank or Backline
    plans = set(g._damage_plans([cait, c2, a], na, 0))
    assert {(nc, 0, 0), (0, nc, 0), (0, 0, na)} <= plans


def test_damage_replacement_effects_apply_in_the_order_the_units_controller_picks(db):
    """CR 372 / the example at 467.2.c.5: a unit with a prevent-2 shield and Lotus Trap's doubling takes 3 damage.
    Its controller orders the replacement effects: shield first (1 left, doubled: 2 damage) or doubling first (6, 2
    prevented: 4). The engine always doubled first. Counter Strike's prevent-next with a Ki Barrier shield: the
    shield can take a small hit and keep Counter Strike for later, or Counter Strike can be spent."""
    g = main_phase(db, [_deck(db, "vex_gloomist"), _deck(db, "riven_exile")])
    bf = ("bf", 0)
    lotus = give(g, 0, "Lotus Trap", db)
    ki = give(g, 0, "Ki Barrier", db)
    u = put(g, db, 1, "Mountain Drake", bf)                         # 10 [M]
    g.add_mod(u, "prevent", 2, duration="turn", source=ki)
    g.add_mod(u, "double_damage", True, duration="turn", source=lotus)
    g.restruct()
    g.do_deal([u], 3, Context(0, lotus))
    d = g.run()
    assert d is not None and d.kind == "order_replacement" and d.player == 1, d
    assert sorted(l.split(": ")[1] for l in d.labels) == ["2 damage", "4 damage"]
    g.choose(next(o for o, l in zip(d.options, d.labels) if l.endswith(": 2 damage")))
    g.run()
    assert g.objects[u].damage == 2
    # Counter Strike + a 7 shield, 3 damage: keep Counter Strike (shield absorbs 3) or spend it (shield stays 7)
    v = put(g, db, 1, "Mountain Drake", bf, exclude=(u,))
    cs = give(g, 0, "Counter Strike", db)
    g.add_mod(v, "prevent_next", True, duration="turn", source=cs)
    g.add_mod(v, "prevent", 7, duration="turn", source=ki)
    g.restruct()
    g.pending = None
    g.do_deal([v], 3, Context(0, lotus))
    d = g.run()
    assert d is not None and d.kind == "order_replacement", d
    shield_first = next(o for o, l in zip(d.options, d.labels) if l.startswith(g.label(ki)))
    g.choose(shield_first)
    g.run()
    mods = g.objects[v].mods
    assert g.objects[v].damage == 0
    assert any(m.kind == "prevent_next" for m in mods), "Counter Strike was spent"
    assert any(m.kind == "prevent" and m.value == 4 for m in mods)


def test_a_card_returned_to_hand_in_public_view_stays_known_to_the_opponent(db):
    """A unit returned to its owner's hand (Gust, Rebuke, Star-Crossed, Retreat), a card taken back from the trash
    and a card revealed from the top of the deck and then drawn all moved in public view: every player saw which
    card went to that hand. `knows` forgot them (a new object in hand counted as hidden), so the AI's lookahead
    (policies.determinize) reshuffled them into random cards. Drawn cards stay hidden."""
    import random
    from riftsim.core.policies import determinize
    g = main_phase(db, [_deck(db, "kennen_tempest"), _deck(db, "riven_exile")])
    u = put(g, db, 1, "Stellacorn Herder", ("bf", 0))
    t = put(g, db, 1, "Mountain Drake", ("base", 1), exclude=(u,))
    g._to_zone(g.objects[u], "hand")                    # bounced
    g._to_zone(g.objects[t], "trash")
    g._to_zone(g.objects[t], "hand")                    # returned from the trash
    top = g.players[1].deck[0]
    g.emit("reveal", player=1, cards=[top])
    drawn_revealed = g._draw_raw(1)
    drawn_hidden = g._draw_raw(1)
    assert drawn_revealed == top
    for x in (u, t, drawn_revealed):
        assert g.knows(0, x), g.label(x)
    assert not g.knows(0, drawn_hidden)
    names = sorted(g.objects[x].defn.name for x in (u, t, drawn_revealed))
    for seed in range(5):
        d = determinize(g, 0, random.Random(seed))
        hand = sorted(d.objects[x].defn.name for x in d.players[1].hand)
        for n in names:
            assert hand.count(n) >= names.count(n), (n, hand)
    # facedown cards returned to hand were never seen
    g2 = main_phase(db, [_deck(db, "kennen_tempest"), _deck(db, "riven_exile")])
    h = g2.players[1].hand[0]
    g2._to_zone(g2.objects[h], "facedown")
    g2._to_zone(g2.objects[h], "hand")
    assert not g2.knows(0, h)


def test_hidden_cards_that_choose_a_battlefield_choose_their_own(db):
    """CR 170.7 / 355.10.b: "choose a battlefield" targets the battlefield (Bedeviling Stranger, Resonating Strike) and
    "units at a battlefield" restricts the units' targets (Fox-Fire, Ahri). Played from facedown, those choices must
    be at the battlefield it was hidden at (811.1.d.2-3). The battlefield was chosen freely, so a hidden Stranger
    could return an enemy unit from another crowded battlefield and Fox-Fire could kill units anywhere."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "kaisa_void")])
    _clear_bfs(g, db)
    g.set_bf_controller(0, 0)
    put(g, db, 0, "Stellacorn Herder", ("bf", 0))
    crowd = [put(g, db, 1, "Stellacorn Herder", ("bf", 1)) for _ in range(2)]
    crowd += [put(g, db, 0, "Stellacorn Herder", ("bf", 1)) for _ in range(2)]
    st = give(g, 0, "Bedeviling Stranger", db)
    ff = give(g, 0, "Fox-Fire, Ahri", db)
    assert g.do_hide(0, st, ("bf", 0))
    g.objects[st].facedown_turn = g.turn - 1
    g.restruct()
    _ready_runes(g, 0)
    seen = []

    def pick(d):
        if d.kind == "choose_location":
            seen.append(list(d.options))
        return None
    d = g.run()
    play = next(o for o in d.options if o[0] == "play" and o[1] == st)
    g.choose(play)
    _drive(g, pick=pick)
    assert all(opts == [("bf", 0)] for opts in seen), seen
    assert all(g.objects[u].zone == "board" for u in crowd)
    # Fox-Fire hidden at the same battlefield (Stranger is no longer facedown there): only units there
    assert g.do_hide(0, ff, ("bf", 0))
    g.objects[ff].facedown_turn = g.turn - 1
    g.restruct()
    _ready_runes(g, 0)
    seen.clear()
    killed = []

    def pick2(d):
        if d.kind == "choose_location":
            seen.append(list(d.options))
        if d.kind in ("choose", "choose_many", "choose_from_list"):
            killed.extend(o for o in d.options if o in crowd)
        return None
    d = g.run()
    g.choose(("play", ff))
    _drive(g, pick=pick2)
    assert all(opts == [("bf", 0)] for opts in seen), seen
    assert not killed and all(g.objects[u].zone == "board" for u in crowd)


def test_runes_recycled_together_go_to_the_bottom_in_their_owners_order(db):
    """CR 417.5.a: runes recycled at the same time go to the bottom of the rune deck in the order their owner chooses
    (main deck cards go in a random order, 417.5). Coalesced Energy ("At the end of your turn, recycle all your runes,
    then channel 4 runes exhausted") shuffled them."""
    from riftsim.core.vm import Frame
    from riftsim.core import ops as O
    from riftsim.core.selectors import Sel
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    runes = list(g.players[0].runes)
    doms = {g.objects[u].defn.domains[0] for u in runes}
    assert len(doms) == 2, doms
    last = sorted(doms)[-1]
    before = len(g.players[0].rune_deck)
    g.pending = None
    g.vm_frames.append(Frame([O.Recycle(Sel("rune", side="friendly"))], Context(0, None)))
    asked = 0
    while True:
        d = g.run()
        if d is None or d.kind != "recycle_order":
            break
        asked += 1
        assert d.player == 0
        # put every rune of the other domain first, so the last domain ends at the very bottom
        g.choose(next(o for o in d.options if g.objects[o].defn.domains[0] != last))
    assert asked >= 1
    bottom = g.players[0].rune_deck[before:]
    assert sorted(bottom) == sorted(runes)
    k = sum(1 for u in runes if g.objects[u].defn.domains[0] != last)
    assert all(g.objects[u].defn.domains[0] != last for u in bottom[:k])
    assert all(g.objects[u].defn.domains[0] == last for u in bottom[k:])


def test_a_spell_an_effect_plays_from_the_trash_is_not_banished_like_flow(db):
    """CR 829.1.b: only a spell played for its Flow cost is banished as it leaves the chain. Death from Below's
    "you may play this from your trash for [A]" has no "banish this", so the replayed copy goes back to the trash
    (and can be replayed again); a Flow play (Lightning Rush) is still banished."""
    g = main_phase(db, [_deck(db, "kennen_tempest"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    dfb = give(g, 0, "Death from Below", db)
    foes = []
    for _ in range(2):
        foes.append(put(g, db, 1, "Legion Rearguard", ("bf", 0), exclude=foes))
    assert all((g.chars(u).might or 0) <= 3 for u in foes)
    for r in list(g.players[0].rune_deck)[:6]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == dfb))
    seen = []

    def pick(d):
        seen.append(d.kind)
        if d.kind in ("may", "optional") or (d.kind == "choose" and True in d.options):
            return True if True in d.options else d.options[0]
        return None
    _drive(g, pick=pick)
    assert all(g.objects[u].zone == "trash" for u in foes)       # played twice: both units killed
    assert g.objects[dfb].zone == "trash", (g.objects[dfb].zone, seen)


def test_battle_preparations_chooses_its_runes_as_it_is_played(db):
    """Battle Preparations ("[Show Off] a gear. Give a unit +2 [M] this turn. If you showed off, ready up to 2 runes"):
    runes are public, so they are targets chosen as the spell is played (CR 355.5, 355.10), after the Show Off choice,
    not at resolution. Without a gear shown off nothing is chosen."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "kaisa_void")])
    _clear_bfs(g, db)
    unit = put(g, db, 0, "Legion Rearguard", ("base", 0))
    gear = put(g, db, 0, "Blade of the Exile", ("base", 0))
    bp = give(g, 0, "Battle Preparations", db)
    for r in list(g.players[0].rune_deck)[:6]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == bp))
    kinds = []

    def pick(d):
        kinds.append(d.kind)
        if d.kind == "show_off":
            return gear
        if d.kind == "choose_many":
            return max(d.options, key=lambda o: len(o) if isinstance(o, tuple) else 0)
        return None
    _drive(g, pick=pick, stop=lambda d: any(it.uid == bp and it.finalized for it in g.chain))
    item = next(it for it in g.chain if it.uid == bp)
    picked = item.ctx.vars.get("t2")
    picked = picked if isinstance(picked, tuple) else (picked,)
    assert item.ctx.shown_off and len([u for u in picked if u is not None]) == 2, kinds
    assert all(g.objects[u].exhausted for u in picked)        # the runes paid for it: readied on resolution
    _drive(g)
    assert g.objects[bp].zone == "trash"
    assert not any(g.objects[u].exhausted for u in picked)
    assert g.chars(unit).might == (g.objects[unit].defn.might or 0) + 2


def test_trigger_targets_and_xp_costs_are_chosen_as_the_trigger_is_finalized(db):
    """Kha'Zix, Evolving Hunter ("you may spend 3 XP to deal damage equal to my Might to an enemy unit here") and Lady
    of Clockwork ("you may pay [1] to choose a friendly gear") chose their unit/gear on resolution, after paying; the
    cost is the trigger's base cost (CR 383.3.b) and the object a target (355.10.c.1), both settled as it is finalized.
    Teemo, Strategist follows his errata: only "When I defend", the enemy unit is chosen as the trigger goes on the
    chain, and it takes one Deal of N (CR 418.8), none when nothing with [Hidden] is revealed (715.4)."""
    from riftsim.core import ops as O

    def kinds(code):
        return [type(x).__name__ for x in code or []]
    kz = next(ab for ab in next(c for c in db if c.name == "Kha'Zix, Evolving Hunter").abilities
              if "SpendXP" in kinds(ab.target_code) + kinds(ab.code))
    assert "Choose" in kinds(kz.target_code) and "SpendXP" in kinds(kz.target_code)
    assert "Choose" not in kinds(kz.code) and "SpendXP" not in kinds(kz.code)
    lady = next(c for c in db if c.name == "Lady of Clockwork").abilities[0]
    assert "Choose" in kinds(lady.target_code) and "PayResources" in kinds(lady.target_code)
    assert "Choose" not in kinds(lady.code)
    teemo = [ab for ab in next(c for c in db if c.name == "Teemo, Strategist").abilities if hasattr(ab, "event")]
    assert len(teemo) == 1 and teemo[0].event == "defend_self"
    assert "Choose" in kinds(teemo[0].target_code) and "Choose" not in kinds(teemo[0].code)
    assert kinds(teemo[0].code).count("Deal") == 1 and not any(isinstance(x, O._LoopInit) for x in teemo[0].code
                                                               if hasattr(O, "_LoopInit"))


def test_guards_pays_to_ready_its_soldier_as_a_reflexive_trigger(db):
    """Guards! (errata): "Play a 2 [M] Sand Soldier unit token. Then do this: You may pay [C] to ready it." The
    reflexive item's "you may" and its payment are settled as it is finalized (CR 388.4, 383.3.b), on the chain."""
    g = main_phase(db, [_deck(db, "azir_emperor"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    gd = give(g, 0, "Guards!", db)
    for r in list(g.players[0].rune_deck)[:8]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == gd))
    seen = {}

    def pick(d):
        refl = next((it for it in g.chain if it.kind == "reflexive"), None)
        if refl is not None and d.kind == "yesno" and not refl.finalized:
            seen["asked"] = True
            return True
        if refl is not None and refl.finalized and "tok" not in seen:
            seen["tok"] = refl.ctx.vars.get("__tok")
        return None
    _drive(g, pick=pick)
    assert seen.get("asked") and seen.get("tok") is not None
    assert not g.objects[seen["tok"]].exhausted


def _spell_setup(db, deck, name):
    g = main_phase(db, [_deck(db, deck), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    for r in list(g.players[0].rune_deck)[:8]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    return g, give(g, 0, name, db)


def test_disintegrate_draws_when_its_damage_kills_the_unit(db):
    """Disintegrate (errata: "Deal 3 to a unit at a battlefield. If this kills it, do this: draw 1."): the unit dies of
    lethal damage in the cleanup after the spell resolves (CR 323), so checking "is it in the trash" while resolving
    never drew. It is a reflexive trigger on that death (CR 388)."""
    for name, draws in (("Legion Rearguard", 1), ("Undertitan", 0)):
        g, ds = _spell_setup(db, "kaisa_void", "Disintegrate")
        foe = put(g, db, 1, name, ("bf", 0))
        g.objects[foe].defn = next(c for c in db if c.name == name)
        g.restruct()
        h = len(g.players[0].hand)
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ds))
        _drive(g, pick=lambda d: foe if d.kind == "choose" and foe in d.options else None)
        assert len(g.players[0].hand) - (h - 1) == draws, name
        assert (g.objects[foe].zone != "board") == bool(draws)


def test_dragons_rage_chooses_the_second_unit_in_a_reflexive_trigger(db):
    """Dragon's Rage, Lee Sin (errata: "Move an enemy unit. Then do this: Choose another enemy unit at its
    destination. They deal damage equal to their Mights to each other."): the second unit is chosen as a separate
    reflexive chain item is finalized, after the move (CR 388)."""
    g, dr = _spell_setup(db, "kaisa_void", "Dragon's Rage, Lee Sin")
    a = put(g, db, 1, "Legion Rearguard", ("base", 1))
    b = put(g, db, 1, "Legion Rearguard", ("bf", 0), exclude=(a,))
    put(g, db, 1, "Legion Rearguard", ("bf", 0), exclude=(a, b))         # two units there: a real choice
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == dr))
    seen = {}

    def pick(d):
        if d.kind == "choose" and a in d.options:
            return a
        if d.kind == "choose_location" and ("bf", 0) in d.options:
            return ("bf", 0)
        refl = next((it for it in g.chain if it.kind == "reflexive"), None)
        if refl is not None and d.kind == "choose" and b in d.options:
            seen["refl"] = (refl.finalized, g.objects[a].location)
            return b
        return None
    _drive(g, pick=pick)
    assert seen.get("refl") == (False, ("bf", 0))
    assert g.objects[a].zone != "board" and g.objects[b].zone != "board"     # 2 and 2: both die


def test_when_you_play_a_spell_triggers_on_its_resolution_not_when_countered(db):
    """CR 420.4.a: a trigger on playing a card triggers when the act of playing is completed by the card's resolution
    (Vendetta patch notes: in a trigger condition "play" means "resolve"), and a countered spell never triggers it
    (420.4.a.1). Ravenbloom Student got +1 [M] as the spell was finalized, above the spell, even if it was countered."""
    for counter in (False, True):
        g, sp = _spell_setup(db, "kaisa_void", "Stupefy")
        st = put(g, db, 0, "Ravenbloom Student", ("base", 0))
        foe = put(g, db, 1, "Undertitan", ("bf", 0))
        g.objects[foe].defn = next(c for c in db if c.name == "Undertitan")
        g.restruct()
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == sp))
        seen = []

        def pick(d):
            if d.kind == "choose" and foe in d.options:
                return foe
            if d.kind == "action" and g.chain and not seen:
                seen.append([it.uid for it in g.chain])
                if counter:
                    assert g.do_counter(g.chain[-1].id)
                    return "rerun"
            return None
        _drive(g, pick=pick)
        assert seen[0] == [sp]                 # nothing triggered while the spell waits on the chain
        assert g.chars(st).might == (2 if counter else 3)


def test_salvage_kills_up_to_one_gear_so_it_can_be_played_with_none(db):
    """Salvage errata (Origins): "You may kill up to one gear. Draw 1." (Viktor, Rek'Sai and Sett lists.) The
    auto-script chose exactly one gear as it was played, so Salvage could not be played (to draw) with no gear on the
    board, and a gear had to be chosen whenever one existed."""
    g, sp = _spell_setup(db, "viktor_herald", "Salvage")
    h = len(g.players[0].hand)
    d = g.run()
    assert ("play", sp) in d.options
    g.choose(("play", sp))
    _drive(g)
    assert len(g.players[0].hand) == h        # Salvage left the hand, one card drawn
    g, sp = _spell_setup(db, "viktor_herald", "Salvage")
    gear = put(g, db, 1, "Doran's Shield", ("base", 1))
    g.restruct()
    d = g.run()
    g.choose(("play", sp))
    offered = []

    def pick(d):
        if d.kind in ("choose", "choose_many") and any(o in ((), None) or o == (gear,) or o == gear for o in d.options):
            offered.append(list(d.options))
            return next(o for o in d.options if o in ((), None))
        return None
    _drive(g, pick=pick)
    assert offered and g.objects[gear].zone == "board"


def test_a_reaction_card_hidden_this_turn_cant_be_played_from_facedown_until_the_next_turn(db):
    """CR 811.1.b: "Beginning on the next turn, this gains [Reaction] and you may play this, ignoring its base cost."
    The permission to play it from facedown starts next turn, so a printed [Reaction] (Consult the Past, Lotus Trap,
    Resonating Strike) doesn't let it be flipped the turn it was hidden."""
    g, cp = _spell_setup(db, "kaisa_void", "Consult the Past")
    g.set_bf_controller(0, 0)
    assert g.do_hide(0, cp, ("bf", 0))
    g.restruct()
    assert not any(o[0] == "play" and o[1] == cp for o in g.legal_actions(0))
    g.objects[cp].facedown_turn = g.turn - 1
    g.restruct()
    assert any(o[0] == "play" and o[1] == cp for o in g.legal_actions(0))


def test_mageseeker_warden_stops_enemy_hidden_units_but_not_spells(db):
    """Mageseeker Warden: "While I'm at a battlefield, opponents can only play units to their base." A hidden unit must
    be played to the battlefield it was hidden at (CR 811.1.d.1), so with an enemy Warden at a battlefield it has no
    legal location and can't be played from facedown; hidden spells and the Warden's own side are unaffected."""
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    fae = give(g, 0, "Mischievous Marai", db)
    g.set_bf_controller(0, 0)
    assert g.do_hide(0, fae, ("bf", 0))
    g.objects[fae].facedown_turn = g.turn - 1
    g.restruct()
    assert g._play_locations(0, fae, "facedown") == [("bf", 0)]
    w = put(g, db, 1, "Mageseeker Warden", ("bf", 1))
    g.objects[w].defn = next(c for c in db if c.name == "Mageseeker Warden")
    g.restruct()
    assert g._play_locations(0, fae, "facedown") == []
    assert not any(o[0] == "play" and o[1] == fae for o in g.legal_actions(0))
    g.objects[w].controller = 0
    g.restruct()
    assert g._play_locations(0, fae, "facedown") == [("bf", 0)]


def test_attackers_recalled_after_combat_damage_is_no_result_not_a_defender_win(db):
    """CR 468.3.d: there is "No Result" if units were recalled in step 3d of the combat cleanup (attackers recalled
    because defenders are still there). The engine named the defender the winner, so "When I win a combat" (Nidalee,
    Cat Form defending, Sett deck), "When you win a combat" and Grim Resolve paid out for merely surviving."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "sett_the_boss")])
    _clear_bfs(g, db)
    w = put(g, db, 0, "Mournful Witness", ("base", 0))
    nid = put(g, db, 1, "Nidalee, Cat Form", ("bf", 0))
    g.objects[nid].defn = next(c for c in db if c.name == "Nidalee, Cat Form")
    g.set_bf_controller(0, 1)
    g.objects[nid].stunned = True               # deals no damage
    g.restruct()
    results = []
    emit = g.emit

    def spy(kind, **kw):
        if kind == "combat_result":
            results.append(kw.get("winner"))
        return emit(kind, **kw)
    g.emit = spy
    h = len(g.players[1].hand)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (w,) and o[2] == ("bf", 0)))
    _drive(g)
    assert g.objects[nid].zone == "board" and g.objects[w].location == ("base", 0)
    assert results == [None] and len(g.players[1].hand) == h


def _finalize_yesno(g, label, item):
    """pick for _drive: answers yes to the yes/no whose label has `label`, recording whether its trigger was
    already finalized at that moment."""
    seen = []

    def pick(d):
        if d.kind == "yesno" and any(label in str(x) for x in (d.labels or ())):
            seen.append([it.finalized for it in g.chain if it.kind == "trigger" and it.label == item])
            return True
        return None
    return seen, pick


def test_valley_of_idols_pay_1_is_decided_and_paid_as_the_trigger_is_finalized(db):
    """Valley of Idols (Sett deck): "When a player plays a unit here, they may pay [1] to [Buff] it." A cost right
    after "you may" is the trigger's base cost (CR 383.3.b): yes/no and the [1] come as the trigger is finalized, not
    when it resolves (the hand script asked on resolution). The unit is buffed."""
    g, u = _spell_setup(db, "kaisa_void", "Stellacorn Herder")
    g.objects[g.battlefields[0].uid].defn = _card(db, "Valley of Idols")
    put(g, db, 0, "Forecaster", ("bf", 0))
    g.set_bf_controller(0, 0)
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u and ("bf", 0) in o))
    seen, pick = _finalize_yesno(g, "buff it", "Valley of Idols")
    _drive(g, pick=pick)
    assert seen and seen[0] == [False]
    assert g.objects[u].zone == "board" and g.objects[u].buffs == 1


def test_monastery_of_hirana_spends_the_buff_as_the_trigger_is_finalized(db):
    """Monastery of Hirana (Sett deck): "When you conquer here, you may spend a buff to draw 1." Spending the buff is
    the trigger's base cost (CR 383.3.b), paid as it is finalized."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    g.objects[g.battlefields[0].uid].defn = _card(db, "Monastery of Hirana")
    a = put(g, db, 0, "Forecaster", ("base", 0))
    g.objects[a].buffs = 1
    g.restruct()
    h = len(g.players[0].hand)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and len(o) > 2 and o[1] == (a,) and o[2] == ("bf", 0)))
    seen, pick = _finalize_yesno(g, "spend a buff", "Monastery of Hirana")
    _drive(g, pick=pick)
    assert g.battlefields[0].controller == 0
    assert seen and seen[0] == [False]
    assert g.objects[a].buffs == 0 and len(g.players[0].hand) == h + 1


def test_ravenbloom_prefect_banishes_itself_as_the_trigger_is_finalized(db):
    """Ravenbloom Prefect (Irelia list): "When an opponent plays a gear, you may banish me to banish it." "Banish me"
    is the trigger's base cost (CR 383.3.b): decided and paid as the trigger is finalized, so the Prefect is gone
    before anyone can respond. The hand script asked and banished on resolution. Same change for hand scripts written
    as "if ready: you may exhaust this ..." (Fresh Beans, Solari Shrine, Altar of Memories) and "pay, then if paid"
    (Battlefield Armorer, Fae Porter, Mistfall, Ripper's Bay)."""
    g, ls = _spell_setup(db, "akali_rogue", "Long Sword")
    put(g, db, 0, "Forecaster", ("base", 0))
    pf = put(g, db, 1, "Ravenbloom Prefect", ("base", 1))
    g.objects[pf].defn = _card(db, "Ravenbloom Prefect")
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ls))
    seen, pick = _finalize_yesno(g, "banish me", "Ravenbloom Prefect")
    _drive(g, pick=pick)
    assert seen and seen[0] == [False]
    assert g.objects[pf].zone == "banish" and g.objects[ls].zone == "banish"


def test_hand_scripted_may_costs_are_paid_as_the_trigger_is_finalized(db):
    """CR 383.3.b for hand scripts shaped "if I'm ready: you may exhaust me ..." and "pay [N]; if paid: ...": the
    yes/no and the cost move to the finalize code. Altar of Memories' top-or-bottom pick stays at resolution (it is
    not a mode, CR 355.3), and Deceiver's copied unit is picked after its Reflection exists."""
    from riftsim.core.abilities import Triggered
    want = {"Fresh Beans": "Exhaust", "Solari Shrine": "Exhaust", "Altar of Memories": "Exhaust",
            "Battlefield Armorer": "PayResources", "Fae Porter": "PayResources", "Mistfall": "PayResources",
            "Ripper's Bay": "PayResources", "Ravenbloom Prefect": "Banish"}
    for name, cost in want.items():
        tr = next(a for a in _card(db, name).abilities if isinstance(a, Triggered))
        fin = [type(x).__name__ for x in tr.target_code]
        assert fin[0] == "_TriggerMay" and cost in fin, (name, fin)
        assert "_ModeAsk" not in fin, name
    dec = next(a for a in _card(db, "Deceiver").abilities if isinstance(a, Triggered))
    assert not any(type(x).__name__ == "Choose" and x.out == "__model" for x in dec.target_code)


def test_discard_kill_and_recycle_costs_after_you_may_are_paid_as_the_trigger_is_finalized(db):
    """CR 383.3.b: "you may discard 1 to ..." (Super Mega Death Rocket!, Mordekaiser, Dominating), "you may recycle
    another friendly unit to ..." (Rumble, Hotheaded) and "you may kill 3 other friendly units and/or gear to ..."
    (Bottled Constellation) are the trigger's base cost, decided and paid as it is finalized. The hand scripts paid
    them on resolution. Rocket: the discard happens before the trigger resolves, and it comes back to hand."""
    from riftsim.core.abilities import Triggered
    want = {"Super Mega Death Rocket!, Jinx": "Discard", "Mordekaiser, Dominating": "Discard",
            "Rumble, Hotheaded": "Recycle", "Bottled Constellation": "Do"}
    for name, cost in want.items():
        tr = [a for a in _card(db, name).abilities if isinstance(a, Triggered)][0]
        fin = [type(x).__name__ for x in tr.target_code]
        assert fin[0] == "_TriggerMay" and cost in fin, (name, fin)
        assert not any(type(x).__name__ in ("Discard", "Recycle") for x in tr.code), name
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    a = put(g, db, 0, "Forecaster", ("base", 0))
    r = next(u for u in g.players[0].deck if u != a)
    g.objects[r].defn = _card(db, "Super Mega Death Rocket!, Jinx")
    g._to_zone(g.objects[r], "trash")
    g.restruct()
    hand = list(g.players[0].hand)
    assert hand
    discards = []
    real = g.do_discard

    def spy(p, us, ctx=None, *args, **kw):
        discards.append([it.finalized for it in g.chain if it.kind == "trigger" and it.label == "return from trash"])
        return real(p, us, ctx, *args, **kw)
    g.do_discard = spy
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and len(o) > 2 and o[1] == (a,) and o[2] == ("bf", 0)))
    seen, pick = _finalize_yesno(g, "discard 1", "return from trash")
    _drive(g, pick=pick)
    assert g.battlefields[0].controller == 0
    assert seen and discards and discards[0] == [False]
    assert sum(g.objects[u].zone == "trash" for u in hand) == 1 and g.objects[r].zone == "hand"


def test_bottled_constellation_kills_exactly_3_as_the_trigger_is_finalized(db):
    """Bottled Constellation: "At the start of your Main Phase, you may kill 3 other friendly units and/or gear to score
    1 point." The kill is the base cost (CR 383.3.b): three picks (no fewer) and the kill as the trigger is finalized,
    then 1 point on resolution."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    b = put(g, db, 0, "Bottled Constellation", ("base", 0))
    us = [put(g, db, 0, "Forecaster", ("base", 0), exclude=[b]) for _ in range(4)]
    pts = g.players[0].points
    seen, pick0 = _finalize_yesno(g, "kill 3", "Bottled Constellation")
    log = []
    def pick(d):
        if d.kind == "pick":
            log.append(len(d.options))
        r = pick0(d)
        if r is not None: return r
        if d.kind == "action" and d.player == 0 and g.turn_player == 1 and ("pass",) not in d.options:
            return None
        if d.kind == "action" and ("end_turn",) in d.options and g.turn_player == 1:
            return ("end_turn",)
        return None
    d = g.run(); g.choose(("end_turn",))
    for _ in range(200):
        d = g.run()
        if seen and d.kind == "action" and g.turn_player == 0 and not g.chain: break
        c = pick(d)
        if c is None:
            c = ("end_turn",) if ("end_turn",) in d.options else (("pass",) if ("pass",) in d.options else d.options[0])
        g.choose(c)
    assert seen == [[False]] and log == [4, 3, 2]       # unfinalized at yes; exactly three picks, no "none"
    assert sum(g.objects[u].zone == "trash" for u in us) == 3 and g.players[0].points == pts + 1


def test_a_chosen_player_is_a_target_chosen_as_the_item_is_finalized(db):
    """CR 355.7 / 355.9.a: a player a spell or ability chooses is a target, chosen as the item goes on the chain.
    Bewitching Spirit ("When you play me, choose a player. They discard 1.") and Blade Twirler asked on resolution."""
    for name in ("Bewitching Spirit", "Blade Twirler", "Sabotage"):
        ab = next(a for a in _card(db, name).abilities if hasattr(a, "target_code"))
        assert [type(x).__name__ for x in ab.target_code][:1] == ["ChoosePlayer"], name
        assert not any(type(x).__name__ == "ChoosePlayer" for x in ab.code), name
    g, u = _spell_setup(db, "kaisa_void", "Bewitching Spirit")
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u))
    seen = []

    def pick(d):
        if d.kind == "choose_player":
            seen.append([it.finalized for it in g.chain if it.kind == "trigger" and it.uid == u])
            return 1
        return None
    hands = [len(p.hand) for p in g.players]
    _drive(g, pick=pick)
    assert seen == [[False]]
    assert len(g.players[1].hand) == hands[1] - 1


def test_miss_fortune_captain_first_move_each_turn_is_not_once_each_turn(db):
    """Miss Fortune, Captain: "The first time I move each turn, you may ready something else that's exhausted." The
    "you may" and the thing to ready are settled as the trigger is finalized (CR 383.3.a; the script asked on
    resolution), and declining doesn't make a later move "the first time" (it was a once-each-turn trigger, which
    CR 383.3.e.2.b lets trigger again after a no)."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    mf = put(g, db, 0, "Miss Fortune, Captain", ("base", 0))
    other = put(g, db, 0, "Forecaster", ("base", 0), exclude=[mf])
    g.objects[other].exhausted = True
    g.restruct()
    asked = []

    def pick(d):
        if d.kind == "yesno" and any("ready something" in str(x) for x in (d.labels or ())):
            asked.append([it.finalized for it in g.chain if it.kind == "trigger" and it.uid == mf])
            return False
        return None
    g.do_move([mf], ("bf", 0), Context(0, None))
    _drive(g, pick=pick)
    assert asked == [[False]] and g.objects[other].exhausted
    g.do_move([mf], ("bf", 1), Context(0, None))
    _drive(g, pick=pick)
    assert asked == [[False]] and g.objects[other].exhausted       # second move: no trigger


def test_weaponmaster_may_is_decided_as_the_trigger_is_finalized(db):
    """[Weaponmaster] (CR 821.1.c: "When you play me, you may choose a Card you control with the Equipment tag ...")
    picked the Equipment or "none" at finalize, so a "no" still left the trigger on the chain to resolve. The leading
    "you may" is now a yes/no at finalize, and no removes the trigger (CR 383.3.a.2); with no Equipment there is no
    yes to give. Same for Veiled Temple ("you may ready a friendly gear") and Sivir, Ambitious, which decided late."""
    from riftsim.core.abilities import Triggered
    for name in ("Veiled Temple", "Sivir, Ambitious", "Lucian, Merciless"):
        tr = next(a for a in _card(db, name).abilities if isinstance(a, Triggered))
        assert [type(x).__name__ for x in tr.target_code][:2] == ["_TriggerMay", "Choose"], name
    for with_gear in (True, False):
        g, u = _spell_setup(db, "sett_the_boss", "Lucian, Merciless")
        sw = put(g, db, 0, "Long Sword", ("base", 0)) if with_gear else None
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u and ("base", 0) in o))
        asked, resolved = [], []
        real = g.log

        def spy(kind, **kw):
            if kind == "trigger_declined" and kw.get("label") == "Weaponmaster":
                resolved.append("declined")
            return real(kind, **kw)
        g.log = spy

        def pick(d):
            if d.kind == "yesno" and any("Equipment" in str(x) for x in (d.labels or ())):
                asked.append([it.finalized for it in g.chain if it.label == "Weaponmaster"])
                return False
            return None
        _drive(g, pick=pick)
        if with_gear:
            assert asked == [[False]] and resolved == ["declined"] and g.objects[sw].attached_to is None
        else:
            assert asked == [] and not any(it.label == "Weaponmaster" for it in g.chain)


def test_crumbling_sands_needs_an_opponent_to_have_played_another_spell(db):
    """Crumbling Sands: "Counter a spell if an opponent has played another spell this turn." The auto-script read the
    condition as the caster's [Legion] (another card played by *you*) and chose the spell on resolution. The spell is
    a target chosen as it is played (CR 355.5); the condition counts opponents' spells other than the chosen one."""
    tr = _card(db, "Crumbling Sands").abilities[0]
    assert [type(x).__name__ for x in tr.target_code][:1] == ["Choose"]
    for opp_spell in (False, True):
        g, ds = _spell_setup(db, "kaisa_void", "Discipline")
        cs = give(g, 0, "Crumbling Sands", db)
        unit = put(g, db, 0, "Forecaster", ("base", 0))
        if opp_spell:
            other = next(u for u in g.players[1].deck if g.objects[u].base_defn().type == "spell")
            g.players[1].played_this_turn.append(other)
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ds))
        state = {"cast": False}

        def pick(d):
            if d.kind == "action" and d.player == 0 and not state["cast"]:
                o = next((o for o in d.options if o[0] == "play" and o[1] == cs), None)
                if o is not None:
                    state["cast"] = True
                    return o
            if d.kind == "choose":
                want = ds if state["cast"] else unit
                return next((o for o in d.options if o == want or o == (want,)), None)
            return None
        _drive(g, pick=pick)
        assert state["cast"]
        # Discipline gives the unit +2 [M] when it resolves; countered, it doesn't
        countered = g.chars(unit).might == g.objects[unit].defn.might
        assert countered == opp_spell, opp_spell


def test_garen_legend_draws_when_you_conquer_with_4_units_at_that_battlefield(db):
    """Garen, Might of Demacia (legend): "When you conquer, if you have 4+ units at that battlefield, draw 2." The
    auto condition counted units at the source's place, and a legend has none, so it never drew. "That battlefield"
    is the conquered one (the event's location)."""
    for n, drawn in ((4, 2), (3, 0)):
        g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
        _clear_bfs(g, db)
        lg = g.players[0].legend
        g.objects[lg].defn = _card(db, "Garen, Might of Demacia")
        g.restruct()
        us = []
        for _ in range(n):
            us.append(put(g, db, 0, "Forecaster", ("base", 0), exclude=us))
        h = len(g.players[0].hand)
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "move" and len(o) > 2 and set(o[1]) == set(us) and o[2] == ("bf", 0)))
        _drive(g)
        assert g.battlefields[0].controller == 0
        assert len(g.players[0].hand) - h == drawn, n


def test_tryndamere_counts_the_excess_of_the_conquering_combat_only(db):
    """Tryndamere, Barbarian: "When I conquer after an attack, if you assigned 5 or more excess damage to enemy units,
    you score 1 point." The excess is that combat's (like Sivir, Ambitious); it summed every combat of the turn, so
    3 excess in an earlier combat plus 2 in this one scored."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    bf = ("bf", 0)
    tr = put(g, db, 0, "Tryndamere, Barbarian", bf)
    pts = g.players[0].points
    g.turn_memo[("combat_excess", 0)] = 2                # this combat: 2 (an earlier combat this turn had 3)
    g.turn_memo[("excess_damage", 0)] = 5                # the old whole-turn count
    g.combat = {"attacker": 0, "defender": 1, "bf": 0}
    g.emit("conquer", player=0, loc=bf, bf=0, units=(tr,))
    g.combat = None
    settle(g)
    gained = g.players[0].points - pts
    g.turn_memo[("combat_excess", 0)] = 5
    g.combat = {"attacker": 0, "defender": 1, "bf": 0}
    g.emit("conquer", player=0, loc=bf, bf=0, units=(tr,))
    g.combat = None
    settle(g)
    assert gained == 0 and g.players[0].points - pts == 1


def _ready_runes_left(g, p):
    return sum(1 for u in g.players[p].runes if not g.objects[u].exhausted)


def test_immortal_phoenix_plays_from_the_trash_when_your_spell_kills_a_unit(db):
    """Immortal Phoenix: "When you kill a unit with a spell, you may pay [1][Fury] to play me from your trash." The
    trigger works from the trash (CR 383.2.c.1), and a unit dying to a spell's lethal damage in the cleanup is killed
    by that spell (429.5.c). It was a board trigger and no die event was ever marked as a spell kill, so it never
    fired. Paying [1][Fury] is all it costs (like Flame Chompers' "pay [Fury] to play me")."""
    spent = {}
    for yes in (False, True):
        g, ray = _spell_setup(db, "kaisa_void", "Hextech Ray")
        ph = give(g, 0, "Immortal Phoenix", db)
        g._to_zone(g.objects[ph], "trash")
        foe = put(g, db, 1, "Legion Rearguard", ("bf", 0))
        g.objects[foe].defn = _card(db, "Legion Rearguard")
        g.restruct()
        before = (len(g.players[0].runes), _ready_runes_left(g, 0))
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ray))
        asked = []

        def pick(d):
            if d.kind == "choose" and foe in d.options:
                return foe
            if d.kind == "yesno" and any("play me from your trash" in str(x) for x in (d.labels or ())):
                asked.append(1)
                return yes
            return None
        _drive(g, pick=pick)
        assert g.objects[foe].zone == "trash" and asked
        assert g.objects[ph].zone == ("board" if yes else "trash")
        spent[yes] = (before[0] - len(g.players[0].runes), before[1] - _ready_runes_left(g, 0))
    # the trigger's [1][Fury] is at most two rune actions (exhaust one, recycle one); the Phoenix's [3][Fury] isn't
    # paid on top of it (that made it 6)
    assert sum(spent[True]) - sum(spent[False]) <= 2


def test_immortal_phoenix_triggers_when_your_spell_kills_the_phoenix_itself(db):
    """CR 383.2.c.1 example: Immortal Phoenix triggers from the trash even if the unit you killed with a spell was
    that Immortal Phoenix. A unit killed by an ability, or by damage from an earlier spell, isn't killed with a spell."""
    g, ray = _spell_setup(db, "kaisa_void", "Hextech Ray")
    ph = put(g, db, 0, "Immortal Phoenix", ("bf", 0))
    g.objects[ph].defn = _card(db, "Immortal Phoenix")
    g.restruct()
    dies = []
    emit = g.emit
    g.emit = lambda kind, ctx=None, **kw: (dies.append(kw) if kind == "die" else None, emit(kind, ctx=ctx, **kw))[1]
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ray))
    asked = []

    def pick(d):
        if d.kind == "choose" and ph in d.options:
            return ph
        if d.kind == "yesno" and any("play me from your trash" in str(x) for x in (d.labels or ())):
            asked.append(1)
            return False
        return None
    _drive(g, pick=pick)
    assert g.objects[ph].zone == "trash" and asked
    ev = next(e for e in dies if e["uid"] == ph)
    assert ev["killer"] == 0 and ev["kill_kind"] == "spell"


def test_mask_mother_triggers_when_discarded(db):
    """Mask Mother: "When you discard me, you may pay [1] to give a friendly unit +2 [M] this turn." The trigger fires
    as she goes to the trash; the auto-script had it on the board, where a discarded card never is."""
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    mm = give(g, 0, "Mask Mother", db)
    ally = put(g, db, 0, "Legion Rearguard", ("bf", 0))
    g.objects[ally].defn = _card(db, "Legion Rearguard")
    g.restruct()
    m0 = g.chars(ally).might
    g.do_discard(0, [mm], Context(0, None))
    _drive(g, pick=lambda d: True if d.kind == "yesno" else (ally if d.kind == "choose" and ally in d.options else None))
    assert g.objects[mm].zone == "trash" and g.chars(ally).might == m0 + 2


def test_hand_scripted_unit_choices_are_targets_chosen_when_played(db):
    """Armored Tusker ("deal damage equal to my [Shield] to a unit at a battlefield"), Durand Memorial ("choose a unit
    you control here"), Fae Porter ("pay [Chaos] to move a unit you control"), Pack of Wonders ("[T]: Return another
    friendly gear, unit, or [Hidden] card"), Corrupted Dragon ("move any number of enemy units here"), Zenith Blade
    ("You may move a friendly unit") and Elder Dragon ("choose up to one enemy unit at each location") picked their
    units with an untargeted list on resolution: no Deflect, no "when you choose" triggers, no hidden-card
    restriction, and picked after responses. They are targets chosen as the item goes on the chain (CR 355.10)."""
    from riftsim.core import ops as O
    for name in ("Armored Tusker", "Durand Memorial", "Fae Porter", "Pack of Wonders", "Corrupted Dragon",
                 "Zenith Blade, Leona", "Elder Dragon"):
        ab = next(a for a in _card(db, name).abilities if hasattr(a, "code") and a.code)
        assert not any(isinstance(i, O.ChooseFromList) for i in ab.code), name
        assert any(isinstance(i, O.Choose) and i.targeted for i in (ab.target_code or [])), name


def test_armored_tusker_chooses_its_target_as_the_trigger_is_finalized(db):
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    tu = put(g, db, 0, "Armored Tusker", ("base", 0))
    g.objects[tu].defn = _card(db, "Armored Tusker")
    foe = put(g, db, 1, "Legion Rearguard", ("bf", 1))
    g.objects[foe].defn = _card(db, "Legion Rearguard")
    g.objects[tu].exhausted = False
    g.restruct()
    d = g.run()
    mv = next(o for o in d.options if o[0] == "move" and tu in (o[1] if isinstance(o[1], tuple) else (o[1],)) and o[-1] == ("bf", 0))
    g.choose(mv)
    seen = []

    def pick(d):
        if d.kind == "yesno":
            return True
        if d.kind == "choose" and foe in d.options:
            seen.append([it.finalized for it in g.chain if it.kind == "trigger"])
            return foe
        return None
    _drive(g, pick=pick)
    assert seen == [[False]]                           # chosen before the trigger was finalized
    assert g.objects[foe].zone == "trash"              # 3 damage (Shield 3) kills the 2 [M] Rearguard


def test_treasure_trove_triggers_when_it_leaves_the_board(db):
    """Treasure Trove: "When this leaves the board, draw 1 and channel 1 rune exhausted." CR 383.2.c.3 processes a
    leaves-the-board trigger just before the object changes zones, but the "leave" event was only announced after the
    move, when its board ability no longer worked: it never drew. Also when its death is replaced by a banish
    (383.2.c.3.a example) and when it is returned to hand."""
    for how in ("kill", "banish", "hand"):
        g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
        tt = put(g, db, 0, "Treasure Trove", ("base", 0))
        g.objects[tt].defn = _card(db, "Treasure Trove")
        r = g.players[0].runes.pop()                   # one rune left in the rune deck to channel
        g.players[0].rune_deck.append(r)
        g.objects[r].zone = "rune_deck"
        g.restruct()
        h, runes = len(g.players[0].hand), len(g.players[0].runes)
        if how == "kill":
            g.do_kill([tt], Context(0, tt))
        elif how == "banish":
            g.do_banish([tt], Context(1, None))
        else:
            g.put_in_hand(tt, Context(1, None))
        _drive(g)
        in_hand = 1 if how == "hand" else 0
        assert len(g.players[0].hand) - h == 1 + in_hand, how
        assert len(g.players[0].runes) - runes == 1, how


def test_runeblade_anvil_banishes_the_top_card_when_played_and_when_it_leaves(db):
    """Runeblade Anvil: "When you play this or when this leaves the board, banish the top card of your Main Deck.
    Until your next Ending Phase, you may play that card." Only its "[2][Chaos], [T]: Kill this." line was scripted,
    so neither trigger did anything (script status partial)."""
    g, anvil = _spell_setup(db, "kaisa_void", "Runeblade Anvil")
    g.objects[anvil].defn = _card(db, "Runeblade Anvil")
    g.restruct()
    deck = g.players[0].deck
    top = next(u for u in deck if g.objects[u].base_defn().type == "unit" and (g.objects[u].base_defn().energy or 0) <= 3)
    deck.remove(top)
    deck.insert(0, top)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == anvil))
    _drive(g, stop=lambda d: d.kind == "action" and not g.chain and d.player == 0)
    assert g.objects[anvil].zone == "board"
    assert g.objects[top].zone == "banish"
    assert any(o[0] == "play" and o[1] == top for o in g.legal_actions(0))
    top2 = g.players[0].deck[0]
    g.do_kill([anvil], Context(0, anvil))
    _drive(g, stop=lambda d: d.kind == "action" and not g.chain and d.player == 0)
    assert g.objects[top2].zone == "banish"
    assert any(t["kind"] == "may_play" and t["data"]["uid"] == top2 for t in g.turn_effects)


def test_clocktower_guardian_deathknell_banishes_and_plays_the_top_card(db):
    """Clocktower Guardian: "[Deathknell][>] Banish the top card of your Main Deck. You may play it, ignoring its Energy
    cost." Only its Predict line was scripted (partial), so dying did nothing."""
    for accept in (True, False):
        g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
        cg = put(g, db, 0, "Clocktower Guardian", ("base", 0))
        g.objects[cg].defn = _card(db, "Clocktower Guardian")
        g.restruct()
        deck = g.players[0].deck
        top = max((u for u in deck if g.objects[u].base_defn().type == "unit"),
                  key=lambda u: g.objects[u].base_defn().energy or 0)
        deck.remove(top)
        deck.insert(0, top)
        seen = []

        def pick(d):
            if d.kind == "yesno" and g.chain and g.chain[-1].uid == cg:
                seen.append(d.kind)
                return accept
            return None
        g.do_kill([cg], Context(1, None))
        _drive(g, pick=pick, stop=lambda d: d.kind == "action" and not g.chain and d.player == 0)
        assert seen, "no may-play decision"
        assert g.objects[top].zone == ("board" if accept else "banish"), (accept, g.objects[top].zone)


def test_hextech_gauntlets_equip_cost_is_reduced_by_the_chosen_units_might(db):
    """Hextech Gauntlets: "[Equip] [3][A]. This ability's Energy cost is reduced by the Might of the unit you choose."
    The keyword Equip always cost [3][A] (card partial). With one rune left, only a 3+ Might unit can be chosen, and
    attaching to it costs just the [A]."""
    vanilla = lambda m: next(c.name for c in db if c.is_unit and c.script_status == "vanilla" and c.might == m
                             and not c.is_champion)
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    gl = put(g, db, 0, "Hextech Gauntlets", ("base", 0))
    g.objects[gl].defn = _card(db, "Hextech Gauntlets")
    big = put(g, db, 0, vanilla(3), ("base", 0), exclude=(gl,))
    small = put(g, db, 0, vanilla(1), ("base", 0), exclude=(gl, big))
    for u, n in ((big, vanilla(3)), (small, vanilla(1))):
        g.objects[u].defn = _card(db, n)
    for r in g.players[0].runes[1:]:
        g.objects[r].exhausted = True
    g.restruct()
    d = g.run()
    act = [o for o in d.options if o[0] == "activate" and o[1] == gl]
    assert act, "Equip should be offered: the 3-Might unit makes it cost only [A]"
    g.choose(act[0])
    seen = {}

    def pick(d):
        if d.kind in ("choose", "choose_many", "target") and big in d.options:
            seen["opts"] = list(d.options)
            return big
        return None
    _drive(g, pick=pick, stop=lambda d: d.kind == "action" and not g.chain and d.player == 0)
    assert small not in seen.get("opts", ())          # (a single legal target is chosen without asking)
    assert g.objects[gl].attached_to == big
    pays = [e for e in g.events if e.get("kind") == "event:pay" and e.get("player") == 0]
    assert pays and pays[-1]["energy"] == 0 and len(pays[-1]["power"]) == 1


def test_heartening_soul_gives_friendly_legends_a_might_ability(db):
    """Heartening Soul: 'Friendly legends have "[T]: Give a unit +3 [M] this turn."' The grant was never scripted
    (card partial): the legend had no such ability."""
    vanilla = next(c.name for c in db if c.is_unit and c.script_status == "vanilla" and (c.might or 0) >= 1
                   and not c.is_champion)
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    hs = put(g, db, 0, "Heartening Soul", ("base", 0))
    g.objects[hs].defn = _card(db, "Heartening Soul")
    u = put(g, db, 0, vanilla, ("base", 0), exclude=(hs,))
    g.objects[u].defn = _card(db, vanilla)
    lg = g.players[0].legend
    g.objects[lg].exhausted = False
    g.restruct()
    m0 = g.chars(u).might
    d = g.run()
    acts = [o for o in d.options if o[0] == "activate" and o[1] == lg
            and "+3" in (g.abilities(lg)[o[2]].label or "")]
    assert acts, "the legend should have the granted [T] ability"
    g.choose(acts[0])
    _drive(g, pick=lambda d: u if u in (d.options or ()) and d.kind != "action" else None,
           stop=lambda d: d.kind == "action" and not g.chain and d.player == 0)
    assert g.objects[lg].exhausted
    assert g.chars(u).might == m0 + 3


def test_vilemaw_stops_weaker_enemy_units_here_from_dealing_combat_damage(db):
    """Vilemaw (Master Yi and Vex sideboards): "Enemy units here with less Might than me don't deal combat damage." The
    line was never scripted (card partial)."""
    vanilla = lambda m: next(c.name for c in db if c.is_unit and c.script_status == "vanilla" and c.might == m
                             and not c.is_champion)
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    bf = ("bf", 0)
    vm = put(g, db, 1, "Vilemaw", bf)
    g.objects[vm].defn = _card(db, "Vilemaw")
    foe = put(g, db, 0, vanilla(3), bf, exclude=(vm,))
    g.objects[foe].defn = _card(db, vanilla(3))
    mine = put(g, db, 1, vanilla(1), bf, exclude=(vm, foe))
    g.objects[mine].defn = _card(db, vanilla(1))
    g.restruct()
    assert g.no_combat_damage(foe)                  # enemy, here, 3 < 8
    assert not g.no_combat_damage(mine)             # Vilemaw's own side
    assert not g.no_combat_damage(vm)
    g.objects[foe].location = ("base", 0)
    g.restruct()
    assert not g.no_combat_damage(foe)              # not here any more


def test_emperors_divide_moves_any_number_of_units_from_one_battlefield(db):
    """Emperor's Divide (Master Yi list): "Move any number of friendly units at a battlefield to their base." The
    auto-script capped the choice at 6 units and let the units come from different battlefields."""
    vanilla = next(c.name for c in db if c.is_unit and c.script_status == "vanilla" and not c.is_champion)
    g, ed = _spell_setup(db, "kaisa_void", "Emperor's Divide")
    g.objects[ed].defn = _card(db, "Emperor's Divide")
    at0, at1 = [], []
    used = [ed]
    for i in range(8):
        loc = ("bf", 0) if i < 7 else ("bf", 1)
        u = put(g, db, 0, vanilla, loc, exclude=tuple(used))
        g.objects[u].defn = _card(db, vanilla)
        used.append(u)
        (at0 if i < 7 else at1).append(u)
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ed))
    d = _drive(g, stop=lambda d: d.kind == "choose_many")
    assert d is not None
    opts = [set(o) for o in d.options]
    assert set(at0) in opts                                   # all seven from one battlefield
    assert not any(o & set(at0) and o & set(at1) for o in opts)
    g.choose(next(o for o in d.options if set(o) == set(at0)))
    _drive(g, stop=lambda d: d.kind == "action" and not g.chain and d.player == 0)
    assert all(g.objects[u].location == ("base", 0) for u in at0)
    assert g.objects[at1[0]].location == ("bf", 1)


def test_skyward_strike_is_playable_below_level_6_and_stuns_from_level_6(db):
    """Skyward Strike (Master Yi list): "Move an enemy unit. [Level 6][>] [Stun] an enemy unit." Below level 6 the
    Stun line doesn't apply, so it is played just to move (it needed a second target and was never playable); from
    level 6 the Stun target is required and chosen as the spell is played."""
    van = next(c.name for c in db if c.is_unit and c.script_status == "vanilla" and c.might == 3 and not c.is_champion)
    for xp in (0, 6):
        g, s = _spell_setup(db, "kaisa_void", "Skyward Strike")
        g.players[0].xp = xp
        e = put(g, db, 1, van, ("bf", 0))
        g.objects[e].defn = _card(db, van)
        g.restruct()
        d = g.run()
        acts = [o for o in d.options if o[0] == "play" and o[1] == s]
        assert acts, xp
        g.choose(acts[0])
        _drive(g, pick=lambda d: ("base", 1) if ("base", 1) in d.options else None,
               stop=lambda d: g.objects[s].zone == "trash")
        assert g.objects[s].zone == "trash", xp
        assert g.objects[e].location == ("base", 1), xp
        assert g.objects[e].stunned == (xp >= 6), xp


def test_reckoners_arena_activates_hunt_as_a_conquer_effect(db):
    """Reckoner's Arena (Master Yi list): "When you hold here, activate the conquer effects of units here." [Hunt N] is
    "When I conquer or hold, gain N XP" (CR 823.1.c.1), a conquer effect too (383.4.c), so holding there with a Hunt 3
    unit gains 3 XP for the hold and 3 more when the Arena activates it (383.4.g). The activation only looked for
    "conquer" triggers, so Hunt (a score trigger) gained once."""
    g, _ = _spell_setup(db, "master_yi_wuju", "Discipline")
    g.objects[g.battlefields[0].uid].defn = _card(db, "Reckoner's Arena")
    u = put(g, db, 0, "Voracious Gromp", ("bf", 0))
    g.set_bf_controller(0, 0)
    g.restruct()
    g.players[0].xp = 0
    g.scored.discard((0, 0))
    g._score(0, 0, "hold")
    settle(g)
    assert g.objects[u].zone == "board"
    assert g.players[0].xp == 6


def test_kharox_then_you_may_do_this_is_a_reflexive_chain_item(db):
    """Kharox (Kennen and Vex lists): "When I become [Empowered], choose an opponent. They [Burn 3]. Then you may do
    this: Choose a unit in their trash and play it, ignoring its cost." "Do this:" is a reflexive trigger (CR 388-389):
    after the burn a new item goes on the chain (its "you may" decided as it is finalized, 388.4), so players get
    priority before the unit is played. It was done inline as the trigger resolved."""
    g, _ = _spell_setup(db, "kennen_tempest", "Gust")
    kx = put(g, db, 0, "Kharox", ("base", 0))
    g.objects[kx].defn = _card(db, "Kharox")
    victim = next(u for u in g.players[1].deck if g.objects[u].base_defn().is_unit)
    g._to_zone(g.objects[victim], "trash")
    g.restruct()
    g.do_empower(kx)
    seen = {}

    def stop(d):
        r = [it for it in g.chain if it.kind == "reflexive"]
        if r and "item" not in seen:
            seen["item"] = r[0]
            seen["zone"] = g.objects[victim].zone
        return d.kind == "action" and not g.chain
    _drive(g, pick=lambda d: victim if victim in d.options else (True if d.kind == "yesno" else None), stop=stop)
    assert "item" in seen and seen["zone"] == "trash"
    assert g.objects[victim].zone == "board" and g.objects[victim].controller == 0


def test_tideturner_play_trigger_does_not_move_a_replayed_tideturner(db):
    """Tideturner (Irelia and Kennen lists): "When you play me, you may choose a unit you control at another location.
    Move me to its location and it to my original location." Its play trigger is made while it is still on the chain,
    so "me" had no entry stamp: returned to hand and played again (a new object, CR 124) with the trigger still on the
    chain, the new Tideturner was moved and the chosen unit went to the new one's location. Now the trigger's "me" is
    stamped as the card enters the board, and the swap does nothing once that object is gone."""
    van = next(c.name for c in db if c.is_unit and c.script_status == "vanilla" and c.might == 3
               and not c.is_champion and not c.is_token)
    g, tt = _spell_setup(db, "irelia_blade_dancer", "Tideturner")
    f = put(g, db, 0, van, ("bf", 0))
    g.objects[f].defn = _card(db, van)
    g.set_bf_controller(0, 0)
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[:2] == ("play", tt) and len(o) > 2 and o[2] == ("base", 0)))
    _drive(g, pick=lambda d: True if d.kind == "yesno" else (f if f in d.options else None),
           stop=lambda d: d.kind == "action" and any(it.label == "Tideturner" for it in g.chain))
    assert g.objects[tt].location == ("base", 0)
    o = g.objects[tt]
    g._to_zone(o, "hand")
    g._to_zone(o, "board", location=("bf", 1), controller=0)        # played again elsewhere: a new object
    g.restruct()
    _drive(g, stop=lambda d: d.kind == "action" and not g.chain)
    assert g.objects[tt].location == ("bf", 1)
    assert g.objects[f].location == ("bf", 0)


def test_cost_increases_apply_before_discounts_and_helm_of_suppression(db):
    """CR 356.3-356.4: cost increases are applied before discounts. Vaults of Helia's "your non-token units cost [1]
    more to play this turn" was applied in list order with the discounts, so a [2]-less discount made earlier ate the
    cost to 0 first and the increase then made a 1-cost unit cost [1] (right: 1 + 1 - 2 = 0). Helm of Suppression
    ("Opponents' spells cost [1] more. If this is [Empowered], they cost [1][A] more instead.") had only its Empower
    ability scripted; the increase is now a `cost_increase_all` rule, as is Vex, Cheerless's enemy part."""
    g, unit = _spell_setup(db, "vex_gloomist", "Sneaky Deckhand")
    one = next(c for c in db if c.is_unit and not c.is_token and c.energy == 1 and (c.power or 0) == 0)
    g.objects[unit].defn = one
    g.restruct()
    assert g.card_cost(0, unit, "hand")[0] == 1
    g.add_turn_effect(Context(0, None), "cost_reduce", {"energy": 2}, uses=1)        # "your next unit costs [2] less"
    vaults = next(a for a in _card(db, "Vaults of Helia").abilities if type(a).__name__ == "Triggered")
    g.add_turn_effect(Context(0, None), "cost_reduce", dict(vaults.code[0].data))    # Vaults: [1] more this turn
    assert g.card_cost(0, unit, "hand")[0] == 0
    g.turn_effects.clear()

    helm_card = _card(db, "Helm of Suppression")
    assert helm_card.script_status == "manual"
    helm = put(g, db, 1, "Helm of Suppression", ("base", 1))
    g.objects[helm].defn = helm_card
    sp = give(g, 0, "Gust", db)
    mine = give(g, 1, "Gust", db)
    g.restruct()
    base = _card(db, "Gust")
    assert g.card_cost(0, sp, "hand") == (base.energy + 1, g.card_cost(1, mine, "hand")[1])
    assert g.card_cost(1, mine, "hand")[0] == base.energy                              # its controller's own spells
    assert g.card_cost(0, unit, "hand")[0] == 1                                        # spells only
    g.objects[helm].empowered = 1
    g.restruct()
    e, pw = g.card_cost(0, sp, "hand")
    assert e == base.energy + 1 and len(pw) == (base.power or 0) + 1


def test_hold_em_counts_a_token_unit_played_to_a_battlefield(db):
    """Hold 'Em (Evelynn list: "This costs [2] less if you've played a unit or gear to a battlefield this turn"): tokens
    are played too (CR 185.2.a), but only cards played from the chain set the memo, so a Recruit played to a
    battlefield left it at full cost. A unit played from face down at a battlefield already counted."""
    g, he = _spell_setup(db, "vex_gloomist", "Hold 'Em")
    full = g.card_cost(0, he, "hand")[0]
    g.set_bf_controller(0, 0)
    g.play_token(0, "Recruit", ("base", 0), ctx=Context(0, None))
    g.restruct()
    assert g.card_cost(0, he, "hand")[0] == full                    # to base: no discount
    g.play_token(0, "Recruit", ("bf", 0), ctx=Context(0, None))
    g.restruct()
    assert g.card_cost(0, he, "hand")[0] == full - 2


def test_board_choices_in_five_hand_scripts_are_targets(db):
    """CR 355.10: an object in a public zone named in an ability's text is a target unless it is part of a cost, chosen
    by other players, "must", or "your legend". Five hand scripts chose them as the ability resolved instead:
    Forge of the Fluft (Azir: "[T]: Attach an Equipment you control to a unit you control"), Edge of Night (Irelia,
    Evelynn: "attach it to a unit you control here"), Star Spring ("they may move another unit they control here to its
    base"), Jayce, Man of Progress ("you may kill a friendly gear") and Royal Entourage ("ready or exhaust a legend",
    the 355.10.a example). Now they are chosen as the ability goes on the chain."""
    def targeted(ab):
        return [i for i in (ab.target_code or []) if type(i).__name__ == "Choose" and i.targeted]
    forge = next(a for a in _card(db, "Forge of the Fluft").abilities if type(a).__name__ == "Static").value
    assert len(targeted(forge)) == 2
    edge = next(a for a in _card(db, "Edge of Night").abilities if type(a).__name__ == "Triggered")
    for ab in (edge, _card(db, "Star Spring").abilities[-1], _card(db, "Jayce, Man of Progress").abilities[-1],
               _card(db, "Royal Entourage").abilities[-1]):
        assert targeted(ab), ab.label

    # Edge of Night from face down: the unit is chosen while the trigger is on the chain, before it resolves
    van = next(c.name for c in db if c.is_unit and c.script_status == "vanilla" and not c.is_champion and not c.is_token)
    g, eon = _spell_setup(db, "irelia_blade_dancer", "Edge of Night")
    f = put(g, db, 0, van, ("bf", 0))
    g.objects[f].defn = _card(db, van)
    g.set_bf_controller(0, 0)
    assert g.do_hide(0, eon, ("bf", 0))
    g.objects[eon].facedown_turn = g.turn - 1
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == eon))
    seen = {}

    def stop(d):
        it = next((it for it in g.chain if it.label == "Edge of Night" and it.kind != "gear"), None)
        if it is not None and d.kind == "action":
            seen["t"] = it.ctx.vars.get("t")
        return d.kind == "action" and not g.chain
    _drive(g, stop=stop)
    assert seen.get("t") == f
    assert g.objects[eon].attached_to == f


def test_targons_peak_runes_are_chosen_as_its_delayed_trigger_goes_on_the_chain(db):
    """Targon's Peak (Irelia list; Origins errata: "When you conquer here, ready up to 2 runes at the end of this
    turn"): runes are public, so they are targets (CR 355.10), chosen as the delayed trigger is finalized on the chain
    (CR 355, 383.3). Delayed abilities had no finalize code, so every choice in one was made as it resolved. "At the
    end of this turn" also read the source's current controller, so it never fired once the battlefield had none
    (here: never controlled); it is the delayed ability's controller's Ending Phase."""
    g, _ = _spell_setup(db, "irelia_blade_dancer", "Gust")
    tp = next(a for a in _card(db, "Targon's Peak").abilities if type(a).__name__ == "Triggered")
    delayed = next(i for i in tp.code if type(i).__name__ == "Delayed")
    delayed.run(g, Context(0, g.battlefields[0].uid))
    runes = list(g.players[0].runes)[:3]
    for r in runes:
        g.objects[r].exhausted = True
    g.restruct()
    assert g.delayed[-1].target_code
    settle(g)
    g.choose(("end_turn",))
    seen = {}

    def pick(d):
        it = next((it for it in g.chain if it.label.startswith("Targon's Peak")), None)
        if it is not None and "r" not in seen and d.kind == "action":
            seen["r"] = it.ctx.vars.get("__r")
        if d.kind == "choose_many" and g.chain and not g.chain[-1].finalized:
            return max(d.options, key=len)            # picked while the trigger is being finalized
        return None
    _drive(g, pick=pick, stop=lambda d: "r" in seen and not g.chain and d.kind == "action")
    assert seen["r"]
    picked = seen["r"] if isinstance(seen["r"], (list, tuple)) else [seen["r"]]
    assert all(not g.objects[r].exhausted for r in picked)


def test_undertitan_buffs_all_other_units_even_if_star_crossed_in_response(db):
    """Undertitan: "When you play me, give your other units +2 [M] this turn." The auto-scripter read "your other units"
    (and "your units here": Megatusk; "your other units here": Lord Broadmane, Chakram Dancer) as one chosen friendly
    unit. It is every other unit you control, not a target, and the trigger resolves on its own (CR 383) when an
    opponent's Star-Crossed returns Undertitan to hand in response."""
    g, ut = _spell_setup(db, "reksai_void_burrower", "Undertitan")
    g.objects[ut].defn = _card(db, "Undertitan")
    a = put(g, db, 0, "Legion Rearguard", ("base", 0))
    b = put(g, db, 0, "Legion Rearguard", ("bf", 0))
    foe = put(g, db, 1, "Legion Rearguard", ("bf", 0))
    for u in (a, b, foe):
        g.objects[u].defn = _card(db, "Legion Rearguard")
    sc = give(g, 1, "Star-Crossed", db)
    for r in list(g.players[1].rune_deck)[:6]:
        g.players[1].rune_deck.remove(r)
        g.players[1].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 1)
    m0 = {u: g.chars(u).might for u in (a, b, foe)}
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ut and o[-1] == ("base", 0))
             if any(o[0] == "play" and o[1] == ut and o[-1] == ("base", 0) for o in d.options)
             else next(o for o in d.options if o[0] == "play" and o[1] == ut))
    state = {"cast": False}

    def pick(d):
        assert not (d.kind == "choose" and d.player == 0 and ut in d.options and a in d.options), "chose one unit"
        if d.player == 1 and d.kind == "action" and not state["cast"] and g.chain and any(
                o[0] == "play" and o[1] == sc for o in d.options):
            state["cast"] = True
            return next(o for o in d.options if o[0] == "play" and o[1] == sc)
        if d.kind == "choose" and d.player == 1:
            return ut if ut in d.options else (foe if foe in d.options else None)
        return None
    _drive(g, pick=pick)
    assert state["cast"] and g.objects[ut].zone == "hand"
    assert g.chars(a).might == m0[a] + 2 and g.chars(b).might == m0[b] + 2
    assert g.objects[foe].zone == "hand" or g.chars(foe).might == m0[foe]
    for name in ("Megatusk", "Lord Broadmane", "Chakram Dancer"):
        assert not any(type(i).__name__ == "Choose" for ab in _card(db, name).abilities
                       for i in (getattr(ab, "target_code", None) or [])), name


def test_deploy_gear_dies_when_an_opponent_holds_its_battlefield(db):
    """[Deploy] (CR 830.1.b) includes "When an opponent holds here, kill this." Only the play permission and the
    no-recall rule were scripted, so The Good Stuff (Evelynn list) stayed on a battlefield the opponent held. Its own
    "When you hold here, return this to its owner's hand" still works for its controller."""
    for holder, zone in ((0, "hand"), (1, "trash")):
        g, _ = _spell_setup(db, "kaisa_void", "Gust")
        gs = put(g, db, 0, "The Good Stuff", ("bf", 0))
        g.objects[gs].defn = _card(db, "The Good Stuff")
        put(g, db, holder, "Legion Rearguard", ("bf", 0))
        g.set_bf_controller(0, holder)
        g.restruct()
        g.scored.discard((holder, 0))
        g._score(holder, 0, "hold")
        settle(g)
        assert g.objects[gs].zone == zone, holder


def test_ziggs_bomb_token_deathknell_deals_2_and_kills_the_other_bombs_there(db):
    """Ziggs, Explosive (Riven list) plays Bomb gear tokens: "[Deploy] [Deathknell] Deal 2 to an enemy unit here and kill
    all other Bombs you control here." Only Deploy was scripted, so a dying Bomb did nothing. Now one Bomb dying deals 2
    to an enemy unit there and kills your other Bombs there, whose own Deathknells deal 2 more; Bombs elsewhere stay."""
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    put(g, db, 0, "Legion Rearguard", ("bf", 0))
    e = put(g, db, 1, "Undertitan", ("bf", 0))
    g.objects[e].defn = _card(db, "Undertitan")
    bombs = [g.play_token(0, "Bomb", ("bf", 0)) for _ in range(2)]
    away = g.play_token(0, "Bomb", ("bf", 1))
    g.restruct()
    settle(g)
    g.do_kill([bombs[0]])
    settle(g)
    assert all(b not in g.objects or g.objects[b].zone != "board" for b in bombs)
    assert g.objects[away].zone == "board"
    assert g.objects[e].zone == "board" and g.objects[e].damage == 4


def test_you_may_kill_a_friendly_x_to_pays_the_kill_as_the_trigger_is_finalized(db):
    """Dusk Rose Lab (Lillia list: "At the start of your Beginning Phase, you may kill a unit you control here to draw 1")
    and Ziggs, Explosive (Riven list: "When I defend, you may kill a friendly gear to give me +2 [M] this turn"): the kill
    is the trigger's base cost (CR 383.3.b), paid as it is finalized, not when it resolves. It was killed on
    resolution, so a Bomb's Deathknell went on the chain after Ziggs' +2 and players responded with the unit alive."""
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    g.objects[g.battlefields[0].uid].defn = _card(db, "Dusk Rose Lab")
    g.set_bf_controller(0, 0)
    u = put(g, db, 0, "Legion Rearguard", ("bf", 0))
    g.restruct()
    settle(g)
    g.choose(("end_turn",))
    seen = {}

    def pick(d):
        if g.turn_player == 1 and d.kind == "action" and ("end_turn",) in d.options and not g.chain:
            return ("end_turn",)
        if d.kind == "yesno" and any("kill a unit" in str(l) for l in (d.labels or ())):
            return True
        if d.kind == "choose" and u in d.options:
            return u
        if g.chain and d.kind == "action" and g.turn_player == 0 and g.phase == "beginning":
            seen.setdefault("zone", g.objects[u].zone)
        return None
    _drive(g, pick=pick, stop=lambda d: g.turn_player == 0 and g.phase == "main" and d.kind == "action"
           and not g.chain, limit=200)
    assert seen.get("zone") == "trash", seen        # dead while the trigger waits on the chain
    assert g.objects[u].zone == "trash"

    zig = _card(db, "Ziggs, Explosive")
    trig = next(a for a in zig.abilities if type(a).__name__ == "Triggered")
    names = [type(i).__name__ for i in trig.target_code]
    assert "Kill" in names and "Kill" not in [type(i).__name__ for i in trig.code]


def test_spend_a_buff_kill_me_and_burn_costs_are_paid_as_the_trigger_is_finalized(db):
    """CR 383.3.b: the cost before "to" in "When ..., you may <cost> to ..." is the trigger's base cost, paid as it is
    finalized. Three cards still paid it on resolution: Wildclaw Shaman ("When you play me, you may spend a buff to buff
    me and ready me"), Overzealous Fan ("When I defend, you may kill me to move an attacking unit to its base") and
    Shadow Order Disciple ("When I move, you may [Burn 1] to give me +1 [M] this turn")."""
    from riftsim.core.abilities import Triggered
    for name, cost in (("Overzealous Fan", "Kill"), ("Shadow Order Disciple", "Burn"), ("Wildclaw Shaman", "SpendBuff")):
        trig = next(a for a in _card(db, name).abilities if isinstance(a, Triggered))
        assert cost in [type(i).__name__ for i in trig.target_code], name
        assert cost not in [type(i).__name__ for i in trig.code], name

    g, u = _spell_setup(db, "kaisa_void", "Wildclaw Shaman")
    a = put(g, db, 0, "Forecaster", ("base", 0))
    g.objects[a].buffs = 1
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u and ("base", 0) in o))
    seen, pick = _finalize_yesno(g, "spend a buff", "Wildclaw Shaman")

    def pick2(d):
        r = pick(d)
        if r is None and d.kind == "action" and g.chain and not seen[1:]:
            seen.append(g.objects[a].buffs)          # first priority with the trigger on the chain
        return r
    _drive(g, pick=pick2)
    assert seen and seen[0] == [False] and seen[1] == 0, seen
    assert g.objects[a].buffs == 0 and g.objects[u].buffs == 1 and not g.objects[u].exhausted


def test_ruined_monastery_channels_with_an_empty_hand(db):
    """Ruined Monastery (Kennen list): "When you conquer here, you may discard 1 and channel 1 rune exhausted." The discard
    is not a cost (no "to"), so with an empty hand you may still say yes and channel (CR 055: do as much as you can). The
    yes/no gate meant for "you may discard 1 to ..." costs refused the trigger with an empty hand."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    g.objects[g.battlefields[0].uid].defn = _card(db, "Ruined Monastery")
    a = put(g, db, 0, "Forecaster", ("base", 0))
    for u in list(g.players[0].hand):
        g._to_zone(g.objects[u], "trash")
    g.restruct()
    runes = len(g.players[0].runes)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and len(o) > 2 and o[1] == (a,) and o[2] == ("bf", 0)))
    seen, pick = _finalize_yesno(g, "channel 1 rune", "Ruined Monastery")
    _drive(g, pick=pick)
    assert g.battlefields[0].controller == 0
    assert seen, "yes/no never offered"
    assert len(g.players[0].runes) == runes + 1


def test_the_harrowing_offers_only_units_that_can_be_played(db):
    """The Harrowing (Kennen list): "Play a unit from your trash, ignoring its Energy cost." Its Power cost is still paid,
    so a unit whose Power can't be paid can't be played. The pick offered every unit in the trash, so choosing an
    unplayable one skipped the mandatory play while a playable unit was there (CR 055, 420.3)."""
    g, _ = _spell_setup(db, "kaisa_void", "Hextech Ray")
    doms = {d for r in g.players[0].runes for d in g.objects[r].defn.domains}
    assert "order" not in doms and "fury" in doms
    bad = put(g, db, 0, "Undertitan", ("base", 0))            # [Order] power: can't be paid with these runes
    good = put(g, db, 0, "Magma Wurm", ("base", 0))           # [Fury] power: can
    for u in (bad, good):
        g._to_zone(g.objects[u], "trash")
    g.restruct()
    eff = next(a for a in _card(db, "The Harrowing").abilities if type(a).__name__ == "SpellEffect")
    pick = next(i for i in eff.target_code if type(i).__name__ == "Choose")
    opts = pick.sel.candidates(g, Context(0, None))
    assert good in opts and bad not in opts


def test_reksai_breacher_gives_unit_tokens_accelerate(db):
    """Rek'Sai, Breacher: "Friendly units played from anywhere other than a player's hand have [Accelerate]." A token
    is played (CR 185.2.a, 350.2) following the steps of playing a card, created on the chain (440.2.c), never from a
    hand, so it may pay [1][C] (any Power: tokens have no domain, 185.3.b) to enter ready. Tokens were put on the board
    without that optional cost."""
    for breacher, pay in ((True, True), (True, False), (False, None)):
        g, dc = _spell_setup(db, "reksai_void_burrower", "Desert's Call")
        if breacher:
            put(g, db, 0, "Rek'Sai, Breacher", ("base", 0))
        asked = []

        def pick(d):
            if d.kind == "pay" and (d.info or {}).get("accelerate_token"):
                asked.append(d)
                return next(o for o in d.options if o != "decline") if pay else "decline"
            if d.kind == "choose_location":
                return ("base", 0)
            if d.kind == "additional_cost" and (d.info or {}).get("cost") == "repeat":
                return False
            return None

        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == dc))
        _drive(g, pick=pick)
        soldiers = [u for u, o in g.objects.items() if o.zone == "board" and o.defn.name == "Sand Soldier"]
        assert len(soldiers) == 1
        s = g.objects[soldiers[0]]
        assert bool(asked) == breacher
        assert s.exhausted == (not pay)


def test_firelights_hideout_accelerate_goes_to_the_next_unit_played_even_a_token(db):
    """Firelights' Hideout: "When you conquer here, the next unit you play this turn has [Accelerate]." A unit token is
    played (CR 185.2.a), so it is that next unit: it may pay [1][C] to enter ready and uses the grant up."""
    g, dc = _spell_setup(db, "reksai_void_burrower", "Desert's Call")
    g.add_turn_effect(Context(0, dc), "grant_accelerate", {}, uses=1)
    asked = []

    def pick(d):
        if d.kind == "pay" and (d.info or {}).get("accelerate_token"):
            asked.append(d)
            return next(o for o in d.options if o != "decline")
        if d.kind == "choose_location":
            return ("base", 0)
        if d.kind == "additional_cost" and (d.info or {}).get("cost") == "repeat":
            return False
        return None

    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == dc))
    _drive(g, pick=pick)
    soldiers = [o for o in g.objects.values() if o.zone == "board" and o.defn.name == "Sand Soldier"]
    assert len(asked) == 1 and len(soldiers) == 1 and not soldiers[0].exhausted
    assert not [t for t in g.turn_effects if t["kind"] == "grant_accelerate"]


def test_walking_roost_bird_is_played_by_the_opponent_with_their_accelerate(db):
    """Walking Roost: "When you play me, choose an opponent. They play a 1 [M] Bird unit token with [Deflect]." They
    play it (CR 182: they control it), so their own Rek'Sai, Breacher gives it [Accelerate] (CR 185.2.a) and they decide
    whether to pay [1][C] for it to enter ready. The Bird was put into their base with no play steps."""
    g, roost = _spell_setup(db, "reksai_void_burrower", "Walking Roost")
    put(g, db, 1, "Rek'Sai, Breacher", ("base", 1))
    for r in list(g.players[1].rune_deck)[:4]:
        g.players[1].rune_deck.remove(r)
        g.players[1].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 1)
    asked = []

    def pick(d):
        if d.kind == "pay" and (d.info or {}).get("accelerate_token"):
            asked.append(d.player)
            return next(o for o in d.options if o != "decline")
        if d.kind == "choose_location":
            return ("base", 0)
        return None

    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == roost and (len(o) < 3 or o[2] == ("base", 0))))
    _drive(g, pick=pick)
    birds = [o for o in g.objects.values() if o.zone == "board" and o.defn.name == "Bird"]
    assert asked == [1]
    assert len(birds) == 1 and birds[0].controller == 1 and birds[0].location == ("base", 1) and not birds[0].exhausted


def test_invigorating_bloom_needs_a_ready_mighty_unit_to_activate(db):
    """Invigorating Bloom (Lillia list: "Exhaust a friendly [Mighty] unit, [T]: Draw 1."): the unit is part of the
    cost, so the ability can't be activated without a ready friendly Mighty unit (CR 357); it was offered anyway and
    then drew for free. Iron Revenant's "Banish a unit or gear from your trash, [T]: [Add] [A]" was also a payment
    source that never banished anything."""
    g, bloom = _spell_setup(db, "kaisa_void", "Invigorating Bloom")
    g._to_zone(g.objects[bloom], "board", location=("base", 0), controller=0)
    g.objects[bloom].exhausted = False
    put(g, db, 0, "Noxus Hopeful", ("base", 0))
    g.restruct()
    acts = lambda: [o for o in g.run().options if o[0] == "activate" and o[1] == bloom]
    assert acts() == []
    big = put(g, db, 0, "Undertitan", ("base", 0))
    g.dirty, g.pending = True, None
    opts = acts()
    assert opts
    hand = len(g.players[0].hand)
    g.choose(opts[0])
    _drive(g)
    assert g.objects[big].exhausted and g.objects[bloom].exhausted and len(g.players[0].hand) == hand + 1

    from riftsim.core import payment
    rev = put(g, db, 0, "Iron Revenant", ("base", 0))
    assert not [s for s in payment.add_sources(g, 0) if s[0] == rev]


def test_veiled_temple_gear_is_a_target(db):
    """Veiled Temple (Ornn list: "When you conquer here, you may ready a friendly gear. If it's an Equipment, you may
    detach it."): the gear is a public object named in the text and not part of a cost, so it is a target (CR 355.10),
    chosen as the trigger goes on the chain."""
    ab = next(a for a in _card(db, "Veiled Temple").abilities if type(a).__name__ == "Triggered")
    picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
    assert picks and all(i.targeted for i in picks)


def test_trash_returns_and_curator_runes_are_targets(db):
    """CR 355.10.a: an object in a public zone named in the text is a target ("Return a unit from your trash to your
    hand" is the rule's own example). The auto "return a <card> from your trash to your hand" (Aspiring Engineer in the
    Ornn list, Morbid Return, Cemetery Attendant, ...) and Nasus, Curator of the Sands' "ready up to 2 runes" (Nasus
    list) chose untargeted; now they are targets chosen as the item goes on the chain."""
    for name in ("Aspiring Engineer", "Curator of the Sands"):
        ab = next(a for a in _card(db, name).abilities if type(a).__name__ == "Triggered")
        picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
        assert picks and all(i.targeted for i in picks), name


def test_plays_from_the_trash_choose_targets(db):
    """CR 355.10.a: a card in a trash (a public zone) named in the text is a target. The Harrowing (Kennen list: "Play a
    unit from your trash, ignoring its Energy cost") picked the unit as it resolved, so it could be played with no unit
    to play; now the unit is chosen as the spell is played and the spell needs one. Kharox ("Choose a unit in their
    trash and play it") and Fizz, Trickster (Diana list: "you may play a spell from your trash ...") choose targets too."""
    for name in ("The Harrowing", "Fizz, Trickster"):
        ab = next(a for a in _card(db, name).abilities if type(a).__name__ in ("SpellEffect", "Triggered"))
        picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
        assert picks and all(i.targeted for i in picks), name
    g, h = _spell_setup(db, "kennen_tempest", "The Harrowing")
    for u in list(g.players[0].trash):
        if g.objects[u].base_defn().is_unit:
            g.players[0].trash.remove(u)
    g.dirty, g.pending = True, None
    assert not [o for o in g.run().options if o[0] == "play" and o[1] == h]
    wurm = put(g, db, 0, "Shipyard Skulker", ("base", 0))
    g._to_zone(g.objects[wurm], "trash")
    g.restruct()
    g.dirty, g.pending = True, None
    opts = [o for o in g.run().options if o[0] == "play" and o[1] == h]
    assert opts
    g.choose(opts[0])
    _drive(g)
    assert g.objects[wurm].zone == "board"


def test_disempower_removes_one_of_several_empowered_statuses(db):
    """Kayle, Justified (Fiora list) can be Empowered up to three times, a stacking status (CR 442.1.c.1). Disempowering
    an object with several Empowered statuses removes one of them (CR 443.1.b), not all: Lacerate on a triple-empowered
    Kayle leaves her empowered twice (+4 [M], no Deflect 3 / Ganking)."""
    from riftsim.core import ops
    from riftsim.core.vm import Ref
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    k = put(g, db, 0, "Kayle, Justified", ("base", 0))
    m = g.chars(k).might
    for _ in range(3):
        g.do_empower(k)
    c = Context(1, None)
    c.vars["t"] = k
    ops.Disempower(Ref("t")).run(g, c)
    assert g.objects[k].empowered == 2
    ch = g.chars(k)
    assert ch.might == m + 4 and not ch.keywords.get("ganking") and ch.kw("deflect") < 3
    g.do_disempower(k, c)
    g.do_disempower(k, c)
    assert g.objects[k].empowered == 0 and g.chars(k).might == m
    g.do_disempower(k, c)          # not empowered: does nothing (CR 443.1.a.1)
    assert g.objects[k].empowered == 0


def test_dragon_form_sets_base_might_in_the_trait_layer(db):
    """Dragon Form (Rek'Sai list: "Choose a unit. Its base Might becomes 5 this turn.") and Herald of the Emperor only
    raised the unit's Might to 5. Base Might is a trait (CR 143.2.a, its own example), set before the arithmetic layer:
    a bigger unit drops to 5, and +[M] effects given earlier or later this turn still apply on top."""
    from riftsim.core import ops
    from riftsim.core.vm import Ref
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    big = put(g, db, 1, "Magma Wurm", ("bf", 0))
    small = put(g, db, 0, "Lecturing Yordle", ("bf", 0))
    assert g.chars(big).might > 5
    c = Context(0, None)
    g.add_mod(small, "might", 2, duration="turn", source=None)          # an earlier +2 [M] this turn
    for u in (big, small):
        c.vars["t"] = u
        ops.SetMight(Ref("t"), 5, base=True).run(g, c)
    assert g.chars(big).might == 5
    assert g.chars(small).might == 7
    g.add_mod(big, "might", 1, duration="turn", source=None)
    assert g.chars(big).might == 6
    dragon = next(c for c in db if c.name == "Dragon Form")
    assert any(isinstance(i, ops.SetMight) and i.base for a in dragon.abilities for i in (a.code or []))


def test_soulgorger_chooses_its_trash_unit_as_a_target(db):
    """Soulgorger (Mel list: "When you play me, you may play a unit from your trash, ignoring its Energy cost") picked
    the unit untargeted as the trigger resolved. The unit is in a public zone and named in the text, so it is a target
    (CR 355.10.a): "you may" and the unit are decided as the trigger goes on the chain (CR 383.3.a), like Fizz."""
    ab = next(a for a in _card(db, "Soulgorger").abilities if type(a).__name__ == "Triggered")
    picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
    assert picks and all(i.targeted for i in picks)
    assert not any(type(i).__name__ in ("Choose", "ChooseFromList") for i in ab.code)
    g, sg = _spell_setup(db, "kennen_tempest", "Soulgorger")
    for r in list(g.players[0].rune_deck)[:4]:          # [8] + 2 Chaos: 12 runes
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    for u in list(g.players[0].trash):
        g.players[0].trash.remove(u)
    skulk = put(g, db, 0, "Shipyard Skulker", ("base", 0))
    g._to_zone(g.objects[skulk], "trash")
    g.restruct()
    g.dirty, g.pending = True, None
    g.choose(next(o for o in g.run().options if o[0] == "play" and o[1] == sg))
    _drive(g)
    assert g.objects[skulk].zone == "board"


def test_when_you_empower_something_else_needs_your_empower(db):
    """Soul's Reflection (Mel list legend) and Matriarch of War: "When you empower something else, empower me." The
    trigger read the empowered object's controller as "you", so an enemy Sanction ("Empower a unit") on your unit
    empowered them, and your Sanction on an enemy unit didn't. "You" is the player who empowers (the event's `by`)."""
    from riftsim.core import ops
    from riftsim.core.vm import Ref
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    mat = put(g, db, 0, "Matriarch of War", ("base", 0))
    mine = put(g, db, 0, "Kayle, Justified", ("base", 0))
    theirs = put(g, db, 1, "Kayle, Justified", ("base", 1))

    def empower(by, uid):
        c = Context(by, None)
        c.vars["t"] = uid
        ops.Empower(Ref("t")).run(g, c)
        settle(g)

    empower(1, mine)                     # the opponent empowers my unit: not "you empower"
    assert g.objects[mat].empowered == 0
    empower(0, theirs)                   # I empower an enemy unit: "you empower something else"
    assert g.objects[mat].empowered == 1


def test_tail_cloaked_matriarch_chooses_its_trash_unit_as_a_target(db):
    """Tail-Cloaked Matriarch (Kennen list: "When I become [Empowered], you may choose a unit in your trash with Energy
    cost no more than [3] and Power cost no more than [A]. Play it to your base, ignoring its cost.") picked the unit
    untargeted. A card in the trash named in the text is a target (CR 355.10.a), chosen with the "you may" as the
    trigger is finalized (CR 383.3.a); a bigger unit is no pick."""
    from riftsim.core import ops
    from riftsim.core.vm import Ref
    ab = next(a for a in _card(db, "Tail-Cloaked Matriarch").abilities if type(a).__name__ == "Triggered")
    picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
    assert picks and all(i.targeted for i in picks)
    assert not any(type(i).__name__ in ("Choose", "ChooseFromList") for i in ab.code)
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    for u in list(g.players[0].trash):
        g.players[0].trash.remove(u)
    tm = put(g, db, 0, "Tail-Cloaked Matriarch", ("base", 0))
    skulk = put(g, db, 0, "Shipyard Skulker", ("base", 0))
    big = put(g, db, 0, "Kai'Sa, Survivor", ("base", 0))
    for u in (skulk, big):
        g._to_zone(g.objects[u], "trash")
    g.restruct()
    assert ab.target_code[0].may.body[0].sel.candidates(g, Context(0, tm)) == [skulk]
    c = Context(0, tm)
    c.vars["t"] = tm
    ops.Empower(Ref("t")).run(g, c)
    settle(g)
    assert g.objects[skulk].zone == "board" and g.objects[skulk].location == ("base", 0)
    assert g.objects[big].zone == "trash"


@pytest.mark.parametrize("name", ["Spectral Matron", "Miss Fortune, Captain", "Jayce, Brilliant Inventor",
                                  "Dark Child, Starter"])
def test_public_objects_named_in_triggers_are_targets(db, name):
    """CR 355.10: a public object named in a trigger's text is a target unless a listed exception applies. These picked
    it untargeted (no Deflect tax, no "when you choose" triggers, no hidden restriction): Spectral Matron's unit in
    your trash (355.10.a), Miss Fortune, Captain's and Jayce, Brilliant Inventor's "something else that's exhausted",
    Dark Child, Starter's "up to 2 runes" (like Gentle Gemdragon)."""
    for ab in _card(db, name).abilities:
        if type(ab).__name__ != "Triggered":
            continue
        picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
        assert picks and all(i.targeted for i in picks), name
        assert not any(type(i).__name__ in ("Choose", "ChooseFromList") for i in ab.code), name


def test_spectral_matron_offers_only_small_playable_units(db):
    """Spectral Matron ("When you play me, you may play a unit costing no more than [3] and no more than [A] from your
    trash, ignoring its cost"): the unit is a target chosen with the may; a bigger unit is no pick, and with no pick the
    may isn't offered."""
    ab = next(a for a in _card(db, "Spectral Matron").abilities if type(a).__name__ == "Triggered")
    sel = next(i for i in ab.target_code if type(i).__name__ == "Choose").sel
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    for u in list(g.players[0].trash):
        g.players[0].trash.remove(u)
    sm = put(g, db, 0, "Spectral Matron", ("base", 0))
    big = put(g, db, 0, "Kai'Sa, Survivor", ("base", 0))
    g._to_zone(g.objects[big], "trash")
    g.restruct()
    assert sel.candidates(g, Context(0, sm)) == []
    skulk = put(g, db, 0, "Shipyard Skulker", ("base", 0))
    g._to_zone(g.objects[skulk], "trash")
    g.restruct()
    assert sel.candidates(g, Context(0, sm)) == [skulk]


def test_last_rites_chooses_its_trash_unit_as_a_target(db):
    """Last Rites (equipped unit: "When I conquer or hold, you may play a unit from your trash. (You still pay its
    costs.)") picked the unit untargeted as the trigger resolved, and offered units whose cost couldn't be paid. A card
    in the trash named in the text is a target (CR 355.10.a), decided with the "you may" as the trigger is finalized
    (CR 383.3.a); only units that can be played are picks."""
    card = _card(db, "Last Rites")
    abs_ = [a for a in card.effect_abilities if type(a).__name__ == "Triggered"]
    assert len(abs_) == 2
    for ab in abs_:
        picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
        assert not picks or all(i.targeted for i in picks)
        assert not any(type(i).__name__ in ("Choose", "ChooseFromList") for i in ab.code)
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    for u in list(g.players[0].trash):
        g.players[0].trash.remove(u)
    holder = put(g, db, 0, "Shipyard Skulker", ("base", 0))
    skulk = put(g, db, 0, "Shipyard Skulker", ("base", 0))
    big = put(g, db, 0, "Kai'Sa, Survivor", ("base", 0))
    for u in (skulk, big):
        g._to_zone(g.objects[u], "trash")
    for r in g.players[0].runes[3:]:          # [3]: the Skulker, not Kai'Sa ([4])
        g.objects[r].exhausted = True
    g.restruct()
    sel = abs_[0].target_code[0].may.body[0].sel
    cands = sel.candidates(g, Context(0, holder))
    assert skulk in cands and big not in cands


def test_heedless_resurrection_chooses_its_trash_unit_as_a_target(db):
    """Heedless Resurrection (Mel list: "As an additional cost to play this, kill a friendly unit. Play a unit from your
    trash that costs no more Energy and no more Power than the killed unit, ignoring its cost.") picked the unit
    untargeted as it resolved. A card in the trash named in the text is a target (CR 355.10.a), chosen as the spell is
    played; targets come before costs (CR 355), so the killed unit is no pick, only a unit that leaves a legal pick can
    be killed, and with no legal pick the spell can't be played."""
    eff = next(a for a in _card(db, "Heedless Resurrection").abilities if type(a).__name__ == "SpellEffect")
    assert any(type(i).__name__ == "Choose" and i.targeted for i in eff.target_code)
    assert not any(type(i).__name__ in ("Choose", "ChooseFromList") for i in eff.code)
    g, hr = _spell_setup(db, "kennen_tempest", "Heedless Resurrection")
    for u in list(g.players[0].trash):
        g.players[0].trash.remove(u)
    for u in [u for u in g.objects if g.objects[u].zone == "board" and g.objects[u].controller == 0
              and g.objects[u].base_defn().is_unit]:
        g._to_zone(g.objects[u], "trash")
    for u in list(g.players[0].trash):
        g.players[0].trash.remove(u)
        g.objects[u].zone = "gone"
    small = put(g, db, 0, "Shipyard Skulker", ("base", 0))       # [3]
    big = put(g, db, 0, "Kai'Sa, Survivor", ("base", 0))          # [4]
    g._to_zone(g.objects[big], "trash")
    g.restruct()
    g.dirty, g.pending = True, None
    assert not any(o[0] == "play" and o[1] == hr for o in g.run().options)   # Kai'Sa costs more than the Skulker
    other = put(g, db, 0, "Shipyard Skulker", ("base", 0))
    g._to_zone(g.objects[other], "trash")
    g.restruct()
    g.dirty, g.pending = True, None
    g.choose(next(o for o in g.run().options if o[0] == "play" and o[1] == hr))
    _drive(g)                                    # kill: only the Skulker; target: the other Skulker, not Kai'Sa
    assert g.objects[small].zone == "trash" and g.objects[other].zone == "board" and g.objects[big].zone == "trash"


def test_explicit_finalize_choices_are_registered_targets(db):
    """Abilities scripted with explicit finalize code (`targets=`: Equip, Janna, Savior, Mordekaiser, Dominating, Elnuk
    Herd, Alpha Strike ...) chose their targets without registering them, so Deflect wasn't charged, "when you choose"
    triggers didn't fire (Irelia, Fervent equipped with Long Sword) and an illegal target was still hit on resolution
    (CR 355.6, 359.3.e). Every targeted public choice in finalize code is now stamped and rechecked."""
    seen = set()
    for c in db:
        if c.name in seen:
            continue
        seen.add(c.name)
        for ab in list(c.abilities) + list(getattr(c, "effect_abilities", None) or []):
            tc = list(getattr(ab, "target_code", None) or [])
            outs = {i.out for i in tc if type(i).__name__ == "Choose" and i.targeted
                    and getattr(i.sel, "zone", None) in ("board", "chain", "trash", "any")}
            stamped = {i.out for i in tc if type(i).__name__ == "_Stamp"}
            assert outs <= stamped, (c.name, outs - stamped)
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    for r in list(g.players[0].rune_deck)[:6]:
        g.players[0].rune_deck.remove(r)
        g.players[0].runes.append(r)
        g.objects[r].zone = "board"
    _ready_runes(g, 0)
    ir = put(g, db, 0, "Irelia, Fervent", ("base", 0))
    sw = put(g, db, 0, "Long Sword", ("base", 0))
    g.dirty, g.pending = True, None
    g.choose(next(o for o in g.run().options if o[0] == "activate" and o[1] == sw))
    _drive(g, pick=lambda d: ir if d.kind == "choose" and ir in d.options else None)
    assert g.objects[sw].attached_to == ir
    assert g.chars(ir).might == 4 + 2 + 1          # Long Sword +2, Irelia's "When you choose me" +1


def test_janna_savior_leaves_an_enemy_unit_that_moved_away(db):
    """Janna, Savior ("... then move up to one enemy unit from here to its base"): the enemy unit chosen as the trigger
    went on the chain was still moved when it had left Janna's battlefield before the trigger resolved (CR 359.3.e.2)."""
    from riftsim.core import ops
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    _clear_bfs(g, db)
    janna = put(g, db, 0, "Janna, Savior", ("bf", 0))
    foe = put(g, db, 1, "Shipyard Skulker", ("bf", 0))
    ab = next(a for a in _card(db, "Janna, Savior").abilities if type(a).__name__ == "Triggered")
    c = Context(0, janna, here=("bf", 0))
    c.vars["self"] = janna
    for ins in ab.target_code:                         # "up to one": pick the enemy unit
        d = ins.run(g, c)
        if d is not None:
            c.vars[d.out] = ((foe,) if d.kind == "choose_many" else foe)
    assert c.vars.get("t") in (foe, (foe,))
    g.objects[foe].location = ("bf", 1)                # it moves away in response
    g.restruct()
    for ins in ab.code:
        assert ins.run(g, c) is None
    assert g.objects[foe].location == ("bf", 1)


@pytest.mark.parametrize("name", ["Hidden Blade", "Retreat", "Detonate"])
def test_its_owner_or_controller_of_an_illegal_target_is_ignored(db, name):
    """Hidden Blade ("Kill a unit at a battlefield. Its controller draws 2."), Detonate (gear) and Retreat ("Return a
    friendly unit to its owner's hand. Its owner channels 1 rune exhausted."): when the target became illegal before the
    spell resolved, "its controller/owner" read nobody and the draw/channel fell back to the caster. Information about
    an illegal target is unavailable, so the instruction is ignored (CR 359.3.e.12)."""
    eff = next(a for a in _card(db, name).abilities if type(a).__name__ == "SpellEffect")
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    kind = "Long Sword" if name == "Detonate" else "Shipyard Skulker"
    side = 0 if name == "Retreat" else 1
    tgt = put(g, db, side, kind, ("bf", 0) if name == "Hidden Blade" else ("base", side))
    c = Context(0, None)
    for ins in eff.target_code:
        d = ins.run(g, c)
        assert d is None
    assert c.vars.get("t") == tgt
    g._to_zone(g.objects[tgt], "hand")                  # it leaves in response: a new object (CR 359.3.e.4)
    g.restruct()
    hands = [len(ps.hand) for ps in g.players]
    runes = [len(ps.runes) for ps in g.players]
    pc = 0
    while pc < len(eff.code):                           # jumps return the next pc; nothing here asks a decision
        r = eff.code[pc].run(g, c)
        assert r is None or isinstance(r, int)
        pc = r if isinstance(r, int) else pc + 1
    assert [len(ps.hand) for ps in g.players] == hands
    assert [len(ps.runes) for ps in g.players] == runes


def test_moonfall_battlefield_is_a_target_rechecked_on_resolution(db):
    """Moonfall ("Choose a battlefield where you have units. You may move up to one enemy unit to that battlefield. Then
    give enemy units there -2 [M] this turn."): the battlefield is a target (CR 170.7). When your units there left in
    response, the enemy unit was still moved there and given -2; the battlefield is illegal, so both are ignored
    (CR 359.3.e.2, 359.3.e.5)."""
    eff = next(a for a in _card(db, "Moonfall").abilities if type(a).__name__ == "SpellEffect")
    assert eff.target_code[0].targeted

    def run(leave):
        g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
        _clear_bfs(g, db)
        mine = put(g, db, 0, "Shipyard Skulker", ("bf", 0))
        there = put(g, db, 1, "Shipyard Skulker", ("bf", 0))
        away = put(g, db, 1, "Shipyard Skulker", ("bf", 1))
        c = Context(0, None)
        for ins in eff.target_code:
            d = ins.run(g, c)
            if d is not None:
                c.vars[d.out] = ("bf", 0) if d.kind == "choose_location" else \
                    ((away,) if d.kind == "choose_many" else away)
        assert c.vars["loc"] == ("bf", 0) and c.vars["__mv"] in (away, (away,))
        if leave:
            g.objects[mine].location = ("base", 0)        # your only unit there leaves in response
            g.restruct()
        pc = 0
        while pc < len(eff.code):
            r = eff.code[pc].run(g, c)
            assert r is None or isinstance(r, int)
            pc = r if isinstance(r, int) else pc + 1
        return g, there, away

    g, there, away = run(False)
    assert g.objects[away].location == ("bf", 0)
    assert g.chars(there).might == g.objects[there].defn.might - 2
    g, there, away = run(True)
    assert g.objects[away].location == ("bf", 1)
    assert g.chars(there).might == g.objects[there].defn.might


@pytest.mark.parametrize("name", ["Defiant Dance", "Deathgrip", "Convergent Mutation"])
def test_a_unit_and_another_unit_needs_two_units(db, name):
    """Defiant Dance ("Give a unit +2 [M] this turn and another unit -2 [M] this turn"), Deathgrip (errata: "Kill a
    friendly unit. If you do, give +[M] equal to its Might to another friendly unit") and Convergent Mutation: each
    choice was checked for legality on its own, so with a single unit on the board the spell was offered though its
    "another unit" target can't be chosen. Every target must be chosen to play it (CR 355.8)."""
    from test_targeting import give

    def offered(two):
        g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
        _clear_bfs(g, db)
        for o in list(g.objects.values()):
            if o.zone == "board" and o.defn.is_unit:
                g._to_zone(o, "trash")
        mine = put(g, db, 0, "Shipyard Skulker", ("bf", 0))
        if two:
            put(g, db, 0, "Shipyard Skulker", ("bf", 1), exclude=(mine,))
        card = give(g, 0, name, db)
        d = g.run()
        return any(isinstance(o, tuple) and card in o for o in d.options)

    assert not offered(False)
    assert offered(True)


@pytest.mark.parametrize("name", ["Back to Back", "Bonds of Strength"])
def test_two_targets_need_two_candidates(db, name):
    """Back to Back ("Give two friendly units each +2 [M] this turn") and Bonds of Strength ("Give two friendly units each +1 [M]") were
    offered with a single unit on the board: legality only asked for one candidate. Every target must be chosen to play
    the spell (CR 355.8)."""
    from test_targeting import give

    def offered(two):
        g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
        _clear_bfs(g, db)
        for o in list(g.objects.values()):
            if o.zone == "board" and o.defn.is_unit:
                g._to_zone(o, "trash")
        mine = put(g, db, 0, "Shipyard Skulker", ("bf", 0))
        if two:
            put(g, db, 0, "Shipyard Skulker", ("bf", 1), exclude=(mine,))
        card = give(g, 0, name, db)
        d = g.run()
        return any(isinstance(o, tuple) and card in o for o in d.options)

    assert not offered(False)
    assert offered(True)


def test_negative_might_is_used_as_is_by_swap_and_increase_to(db):
    """A unit given -4 [M] (Eclipse) at 2 [M] is -2 [M]: treated as 0 when referenced, but effects that calculate
    increases and decreases use the actual value (CR 143.2.c.1). Switcheroo swapped the clamped 0, so the other unit
    ended at 0 and the -2 unit at 2 instead of the other's Might; "increase its Might to N" (Convergent Mutation)
    added N instead of N + 2."""
    g = main_phase(db, [_deck(db, "kaisa_void"), _deck(db, "riven_exile")])
    a = put(g, db, 0, "Shipyard Skulker", ("bf", 0))
    b = put(g, db, 1, "Shipyard Skulker", ("bf", 0), exclude=(a,))
    ma = g.chars(a).might
    g.add_mod(a, "might", -(ma + 2), "turn", None)
    assert g.chars(a).might == 0 and g.chars(a).actual_might == -2
    g.add_mod(b, "might", 4 - g.chars(b).might, "turn", None)          # b is 4 [M]
    sw = next(c for c in db if c.name == "Switcheroo")
    do = next(i for i in sw.abilities[-1].code if type(i).__name__ == "Do")
    ctx = Context(0, None)
    ctx.vars.update(__a=a, __b=b)
    do.fn(g, ctx)
    assert g.chars(a).might == 4
    assert g.chars(b).actual_might == -2 and g.chars(b).might == 0
    cm = next(c for c in db if c.name == "Convergent Mutation")
    sm = next(i for i in cm.abilities[-1].code if type(i).__name__ == "SetMight")
    ctx = Context(1, None)
    ctx.vars.update(t=b, __o=a)
    sm.run(g, ctx)
    assert g.chars(b).might == 4                                       # -2 increased to 4 (was +4 from the clamped 0: 2)


def test_additional_cost_picks_are_not_targets(db):
    """"As an additional cost to play me, kill a friendly unit" doesn't target anything (CR 355.10.c, its own example):
    the auto-scripter built the pick as a targeted Choose (Shimmering Swimmer in the Rek'Sai list, Cruel Patron, Zaun
    Punk, Dune Devourer ...), so it took the hidden-battlefield restriction and the other target rules. Sweep every
    card's additional costs."""
    from riftsim.core.abilities import PlayPermission
    from riftsim.core import ops as O
    bad = []
    for c in db:
        for ab in c.abilities:
            if isinstance(ab, PlayPermission) and ab.perm == "additional_cost":
                ins = (ab.value or (None, [], None))[1] or []
                bad += [c.name for i in ins if isinstance(i, O.Choose) and i.targeted]
    assert not bad, bad


def test_ais_see_iron_revenant_add(db):
    """Iron Revenant (Mordekaiser list legend: "[Reaction][>] Banish a unit or gear from your trash, [T]: [Add] [A].
    Spend this Power only to play units or gear.") is not a payment source (its cost banishes), so activating it is
    the only way to use it; the AIs' option filter dropped every Reaction Add ability as a payment source, so the
    legend was never used. Only Add abilities that payment plans use on their own are left out now."""
    from riftsim.core import payment
    from riftsim.core.policies import ai_options
    g, _ = _spell_setup(db, "kaisa_void", "Invigorating Bloom")
    rev = put(g, db, 0, "Iron Revenant", ("base", 0))
    g.objects[rev].exhausted = False
    dead = put(g, db, 0, "Noxus Hopeful", ("base", 0))
    g._to_zone(g.objects[dead], "trash")
    g.restruct()
    g.dirty, g.pending = True, None
    d = g.run()
    acts = [o for o in d.options if o[0] == "activate" and o[1] == rev]
    assert acts and all(o in ai_options(d, g) for o in acts)
    # automatic payment sources (Kai'Sa, Daughter of the Void's "[T]: [Add] [A]") stay out of the AIs' options
    ks = put(g, db, 0, "Kai'Sa, Daughter of the Void", ("base", 0))
    g.objects[ks].exhausted = False
    g.restruct()
    g.dirty, g.pending = True, None
    d = g.run()
    assert [s for s in payment.add_sources(g, 0) if s[0] == ks]
    assert not [o for o in ai_options(d, g) if o[0] == "activate" and o[1] == ks]


def test_points_changes_refresh_statics(db):
    """Draven, Showboat (Draven list champion: "My Might is increased by your points.") kept his old Might after a
    point was scored or lost: gaining and losing points didn't bump the state version, so the cached characteristics
    stayed until something else changed (CR 478: continuous effects always apply to the current state)."""
    g = _fresh(db)
    d = put(g, db, 0, "Draven, Showboat", ("base", 0))
    base = g.chars(d).might
    g.gain_points(0, 2)
    assert g.chars(d).might == base + 2
    g.lose_points(0, 1)
    assert g.chars(d).might == base + 1
    g.gain_points(1, 3)
    assert g.chars(d).might == base + 1


def test_triggered_add_resolves_immediately(db):
    """CR 430.2: triggered abilities that Add resources finalize immediately and resolve as soon as they are
    finalized; no player gets priority in between (430.2.a). Jhin, Murderous Artist ("When I move, [Add] [1][A]")
    went on the chain like any other trigger, so both players could respond before the Energy and Power arrived."""
    g = _fresh(db)
    j = put(g, db, 0, "Jhin, Murderous Artist", ("base", 0))
    g.objects[j].defn = next(c for c in db if c.name == "Jhin, Murderous Artist")
    g.objects[j].exhausted = False
    g.restruct()
    ps = g.players[0]
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (j,)))
    d = g.run()
    assert not g.chain
    assert ps.energy == 1 and list(ps.power) == ["any"]


def test_mirror_image_copies_its_target_in_a_reflexive_trigger(db):
    """Mirror Image (errata: "Choose a unit. Play a ready Reflection unit token to your base. Then do this: It becomes
    a copy of that unit. Give it [Temporary]."; LeBlanc list): the unit is a target, the copy is a reflexive chain
    item (CR 388) that copies the unit's copyable traits (CR 479.1.b). If the unit has left the board by then, the
    copy is skipped (CR 359.3.e.12) and the Reflection still gets [Temporary]."""
    for bounce in (False, True):
        g, mi = _spell_setup(db, "viktor_herald", "Mirror Image")
        foe = put(g, db, 1, "Undertitan", ("bf", 0))
        g.objects[foe].defn = _card(db, "Undertitan")
        g.restruct()
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == mi))
        seen = []

        def pick(d):
            if d.kind == "choose" and foe in d.options:
                return foe
            refl = next((it for it in g.chain if it.kind == "reflexive"), None)
            if refl is not None and not seen and d.kind == "action":
                seen.append(refl.label)
                if bounce:
                    g._to_zone(g.objects[foe], "hand")
                    g.restruct()
                    return "rerun"
            return None
        _drive(g, pick=pick)
        assert seen == ["it becomes a copy"]
        toks = [u for u, o in g.objects.items() if o.zone == "board" and o.controller == 0 and o.location == ("base", 0)
                and "temporary" in g.chars(u).keywords]
        assert len(toks) == 1
        t = toks[0]
        assert not g.objects[t].exhausted
        assert (g.chars(t).name == "Undertitan") == (not bounce)


def test_glasc_mixologist_chooses_its_trash_unit_as_a_target(db):
    """Glasc Mixologist (LeBlanc list: "[Deathknell] You may play a unit with cost no more than [3] and no more than
    [A] from your trash, ignoring its cost") picked the unit untargeted as the trigger resolved and offered units that
    couldn't be played. The unit is a target (CR 355.10.a), decided with the may as the trigger is finalized (CR
    383.3.a), like Soulgorger; only playable units within the cost limits are picks."""
    ab = next(a for a in _card(db, "Glasc Mixologist").abilities if type(a).__name__ == "Triggered")
    picks = [i for i in (ab.target_code or []) if type(i).__name__ == "Choose"]
    assert picks and all(i.targeted for i in picks)
    assert not any(type(i).__name__ in ("Choose", "ChooseFromList") for i in ab.code)
    g = _fresh(db)
    for u in list(g.players[0].trash):
        g.players[0].trash.remove(u)
    gm = put(g, db, 0, "Glasc Mixologist", ("base", 0))
    small = put(g, db, 0, "Watchful Sentry", ("base", 0), exclude=(gm,))
    other = put(g, db, 0, "Soaring Scout", ("base", 0), exclude=(gm, small))
    big = put(g, db, 0, "Undertitan", ("base", 0), exclude=(gm, small, other))
    for u, name in ((gm, "Glasc Mixologist"), (small, "Watchful Sentry"), (other, "Soaring Scout"), (big, "Undertitan")):
        g.objects[u].defn = _card(db, name)
    for u in (small, other, big):
        g._to_zone(g.objects[u], "trash")
    g.restruct()
    seen = []

    def pick(d):
        if d.kind == "choose" and small in d.options:
            seen.append((tuple(d.options), bool(g.chain) and not g.chain[-1].finalized))
            return small
        return None
    g.do_kill([gm], Context(1, gm))
    g.dirty, g.pending = True, None
    _drive(g, pick=pick)
    assert seen and big not in seen[0][0] and seen[0][1]     # picked while the trigger goes on the chain
    assert g.objects[small].zone == "board"


def test_hold_triggers_resolve_in_the_beginning_phase(db):
    # CR 315.2.b: the Scoring Step is part of the Beginning Phase, so hold triggers resolve before the Channel Phase.
    # LeBlanc, Fragmented dying while a [Hunt] hold trigger is on the chain draws 2 ("If it's your Beginning Phase").
    from riftsim.core.vm import Context
    g = _fresh(db)
    h = put(g, db, 0, "Wuju Apprentice", ("bf", 0))
    g.objects[h].defn = _card(db, "Wuju Apprentice")
    lb = put(g, db, 0, "LeBlanc, Fragmented", ("base", 0), exclude=(h,))
    g.objects[lb].defn = _card(db, "LeBlanc, Fragmented")
    g.battlefields[0].controller = 0
    g.restruct()
    g.phase = "scoring"
    g.turn_memo.pop("scoring_done", None)
    g.dirty, g.pending = True, None
    hand, runes, seen = len(g.players[0].hand), len(g.players[0].runes), False
    for _ in range(30):
        d = g.run()
        if g.chain and not seen:
            assert g.phase == "scoring" and len(g.players[0].runes) == runes    # not channelled yet
            seen = True
            g.do_kill([lb], Context(0, lb))
            g.dirty = True
            continue
        if d is None or g.phase == "main":
            break
        g.choose(("pass",) if ("pass",) in d.options else (False if False in d.options else d.options[0]))
    assert seen and g.phase == "main"
    assert len(g.players[0].hand) - hand == 3        # 2 from LeBlanc's Deathknell + the Draw Phase


def test_detonation_amplifier_kill_to_draw_and_deathknells_here_trigger_twice(db):
    """Detonation Amplifier: "When you play this, you may kill another friendly unit or gear to draw 1" (the kill is the
    trigger's base cost, CR 383.3.b) and "Friendly [Deathknell] effects here trigger an additional time" (was keywords
    only). Watchful Sentry ("[Deathknell] Draw 1") killed as the cost at the Amplifier's battlefield draws 1 + 2."""
    g, amp = _spell_setup(db, "kaisa_void", "Detonation Amplifier")
    ws = put(g, db, 0, "Watchful Sentry", ("bf", 0))
    g.objects[ws].defn = _card(db, "Watchful Sentry")
    g.battlefields[0].controller = 0
    g.restruct()
    h = len(g.players[0].hand)
    d = g.run()
    play = [o for o in d.options if o[0] == "play" and o[1] == amp]
    assert play and all(o[2] == ("bf", 0) or o[2][0] == "bf" for o in play if len(o) > 2)
    g.choose(next(o for o in play if len(o) < 3 or o[2] == ("bf", 0)))
    asked = []

    def pick(d):
        if d.kind == "yesno":
            asked.append(d)
            return True
        if d.kind == "choose" and ws in d.options:
            return ws
        return None
    _drive(g, pick=pick)
    assert asked and g.objects[ws].zone == "trash" and g.objects[amp].location == ("bf", 0)
    assert len(g.players[0].hand) - (h - 1) == 3         # 1 from the Amplifier + Sentry's Deathknell twice

    # a friendly Deathknell elsewhere triggers once; an enemy one here once
    from riftsim.core.vm import Context
    for who, loc, draws in ((0, ("base", 0), 1), (1, ("bf", 0), 1)):
        u = put(g, db, who, "Watchful Sentry", loc, exclude=(ws,))
        g.objects[u].defn = _card(db, "Watchful Sentry")
        g.restruct()
        hs = [len(p.hand) for p in g.players]
        g.do_kill([u], Context(0, u))
        g.dirty = True
        _drive(g)
        assert len(g.players[who].hand) - hs[who] == draws, (who, loc)


def _hold_to_main(g, db, names):
    """P0 controls bf 0 with `names` there; run from the Scoring Step to the Main Phase."""
    us = []
    for n in names:
        u = put(g, db, 0, n, ("bf", 0), exclude=tuple(us))
        g.objects[u].defn = _card(db, n)
        us.append(u)
    g.battlefields[0].controller = 0
    g.restruct()
    g.phase = "scoring"
    g.turn_memo.pop("scoring_done", None)
    g.dirty, g.pending = True, None
    for _ in range(40):
        d = g.run()
        if d is None or (g.phase == "main" and not g.chain and d.kind == "action"):
            return us
        g.choose(("pass",) if ("pass",) in d.options else (True if True in d.options else d.options[0]))
    raise AssertionError("did not reach the Main Phase")


def test_blue_sentinel_doubles_hold_effects_and_adds_at_main_phase(db):
    """Blue Sentinel (was unscripted): "Your hold effects for holding here trigger an additional time" (CR 383.4.d) and
    "When I hold, [Add] [A] at the start of your next Main Phase" (after the pool empties, CR 316.3-316.4)."""
    g = _fresh(db)
    xp0 = g.players[0].xp
    _hold_to_main(g, db, ["Wuju Apprentice"])
    hunt = g.players[0].xp - xp0
    assert hunt > 0 and g.players[0].power == []
    g = _fresh(db)
    xp0 = g.players[0].xp
    _hold_to_main(g, db, ["Wuju Apprentice", "Blue Sentinel"])
    assert g.players[0].xp - xp0 == 2 * hunt                 # the Hunt hold effect triggers twice
    assert sorted(g.players[0].power) == ["any", "any"]      # Sentinel's own hold effect twice: 2 delayed [A]


def test_red_brambleback_doubles_conquer_effects_here(db):
    """Red Brambleback (partial): "Your conquer effects for conquering here trigger an additional time" (CR 383.4.c).
    Kai'Sa, Survivor ("When I conquer, draw 1") conquering with Brambleback there draws 2; Brambleback's own conquer
    buff triggers twice too."""
    for names, draws in ((["Kai'Sa, Survivor"], 1), (["Kai'Sa, Survivor", "Red Brambleback"], 2)):
        g = _fresh(db)
        us = []
        for n in names:
            u = put(g, db, 0, n, ("bf", 0), exclude=tuple(us))
            g.objects[u].defn = _card(db, n)
            us.append(u)
        g.restruct()
        g.pending = None
        h = len(g.players[0].hand)
        g._score(0, 0, "conquer")
        g.dirty = True
        # buff a different friendly unit each time (a unit has at most one buff; both are chosen on the chain)
        picked = []

        def pick(d):
            if d.kind != "choose":
                return None
            o = next((o for o in d.options if o in us and o not in picked), None)
            if o is not None:
                picked.append(o)
            return o
        _drive(g, pick=pick)
        assert len(g.players[0].hand) - h == draws, names
        if len(us) > 1:
            assert sum(g.objects[u].buffs for u in us) == 2


def test_iascylla_moves_an_enemy_unit_at_the_start_of_the_main_phase(db):
    """Iascylla (was unscripted): "When I hold, at the start of your next Main Phase, you may move an enemy unit to this
    battlefield." A delayed trigger; the enemy unit is a target chosen with the may."""
    g = _fresh(db)
    foe = put(g, db, 1, "Watchful Sentry", ("base", 1))
    g.objects[foe].defn = _card(db, "Watchful Sentry")
    g.restruct()
    asked = []

    def pick(d):
        if d.kind == "yesno" and g.chain and g.chain[-1].label.startswith("Iascylla:"):
            asked.append(g.phase)
            return True
        return None
    u = put(g, db, 0, "Iascylla", ("bf", 0), exclude=(foe,))
    g.objects[u].defn = _card(db, "Iascylla")
    g.battlefields[0].controller = 0
    g.restruct()
    g.phase = "scoring"
    g.turn_memo.pop("scoring_done", None)
    g.dirty, g.pending = True, None
    for _ in range(40):
        d = g.run()
        if d is None or (g.phase == "main" and not g.chain and d.kind == "action" and asked):
            break
        c = pick(d)
        g.choose(c if c is not None else (("pass",) if ("pass",) in d.options else d.options[0]))
    assert asked == ["main"]
    assert g.objects[foe].location == ("bf", 0)


def test_empower_statics_sunhawk_rage_amplifier_aurok_general_applied_researchers(db):
    """Keywords-only Empower cards now apply their text: Solari Sunhawk (Empowered: +1 [M] and [Deflect 2]), Rage
    Amplifier (your units +1 [M], +2 if it is Empowered), Aurok General (Empowered: your Empowered units +2 [M]) and
    Applied Researchers (Empowered: your spells cost [1][A] less, to a minimum of [1])."""
    g = _fresh(db)
    hawk = put(g, db, 0, "Solari Sunhawk", ("base", 0))
    base_might = g.chars(hawk).might
    assert g.keyword_value(hawk, "deflect") == 0
    g.objects[hawk].empowered = 1
    g.restruct()
    assert g.chars(hawk).might == base_might + 1 and g.keyword_value(hawk, "deflect") == 2

    g = _fresh(db)
    mine = put(g, db, 0, "Watchful Sentry", ("base", 0))
    foe = put(g, db, 1, "Watchful Sentry", ("base", 1))
    m0, f0 = g.chars(mine).might, g.chars(foe).might
    amp = put(g, db, 0, "Rage Amplifier", ("base", 0))
    assert g.chars(mine).might == m0 + 1 and g.chars(foe).might == f0
    g.objects[amp].empowered = 1
    g.restruct()
    assert g.chars(mine).might == m0 + 2 and g.chars(foe).might == f0

    g = _fresh(db)
    gen = put(g, db, 0, "Aurok General", ("base", 0))
    other = put(g, db, 0, "Watchful Sentry", ("base", 0), exclude=(gen,))
    g0, o0 = g.chars(gen).might, g.chars(other).might
    g.objects[other].empowered = 1
    g.restruct()
    assert (g.chars(gen).might, g.chars(other).might) == (g0, o0)       # General not Empowered: nothing
    g.objects[gen].empowered = 1
    g.restruct()
    assert (g.chars(gen).might, g.chars(other).might) == (g0 + 2, o0 + 2)
    foe = put(g, db, 1, "Watchful Sentry", ("base", 1))
    f0 = g.chars(foe).might
    g.objects[foe].empowered = 1
    g.restruct()
    assert g.chars(foe).might == f0                                     # only your units

    g = _fresh(db)
    res = put(g, db, 0, "Applied Researchers", ("base", 0))
    big = give(g, 0, "Disintegrate", db)
    unit = give(g, 0, "Watchful Sentry", db)
    theirs = give(g, 1, "Disintegrate", db)
    before = {u: g.card_cost(p, u, "hand") for p, u in ((0, big), (0, unit), (1, theirs))}
    g.objects[res].empowered = 1
    g.restruct()
    e, p = before[big]
    assert g.card_cost(0, big, "hand") == (e - 1, p[1:])
    assert g.card_cost(0, unit, "hand") == before[unit]
    assert g.card_cost(1, theirs, "hand") == before[theirs]


def test_tools_of_empire_gives_two_or_four(db):
    """Tools of Empire (keywords only): "[T]: Give a unit +2 [M] this turn. If this is [Empowered], give that unit +4 [M]
    this turn instead." """
    for emp, gain in ((0, 2), (1, 4)):
        g = _fresh(db)
        tools = put(g, db, 0, "Tools of Empire", ("base", 0))
        u = put(g, db, 0, "Watchful Sentry", ("base", 0))
        g.objects[tools].empowered = emp
        g.restruct()
        m0 = g.chars(u).might
        d = g.run()
        act = next(o for o in d.options if o[0] == "activate" and o[1] == tools and "Give a unit" in str(o) or
                   o[0] == "activate" and o[1] == tools and len(o) > 2 and o[2] != 0)
        g.choose(act)
        _drive(g, pick=lambda d: u if d.kind == "choose" and u in d.options else None)
        assert g.chars(u).might == m0 + gain and g.objects[tools].exhausted


def test_sanction_empowers_or_disempowers_until_end_of_turn(db):
    """Sanction (was unscripted): "Choose one — Empower a unit. Disempower it at end of turn. / Disempower a unit that's
    [Empowered]. Empower it at end of turn." """
    for mode in (0, 1):
        g, sp = _spell_setup(db, "irelia_blade_dancer", "Sanction")
        u = put(g, db, 1, "Watchful Sentry", ("base", 1))
        g.objects[u].empowered = mode
        g.restruct()
        d = g.run()
        g.choose(("play", sp))

        def pick(d):
            if d.kind == "mode":
                return mode
            if d.kind == "choose" and u in d.options:
                return u
            return None
        _drive(g, pick=pick)
        assert g.objects[u].empowered == (1 - mode)
        g.choose(("end_turn",))
        _drive(g, stop=lambda d: g.turn_player == 1)
        assert g.objects[u].empowered == mode


def test_fading_memories_gives_temporary_to_a_unit_at_a_battlefield_or_a_gear(db):
    """Fading Memories (was unscripted): "Give a unit at a battlefield or a gear [Temporary]." A unit in base can't be
    chosen."""
    g, sp = _spell_setup(db, "vex_gloomist", "Fading Memories")
    in_base = put(g, db, 1, "Watchful Sentry", ("base", 1))
    at_bf = put(g, db, 1, "Watchful Sentry", ("bf", 0), exclude=(in_base,))
    gear = put(g, db, 1, "Tools of Empire", ("base", 1))
    seen = []

    def pick(d):
        if d.kind == "choose":
            seen.append(list(d.options))
            return at_bf if at_bf in d.options else None
        return None
    g.run()
    g.choose(("play", sp))
    _drive(g, pick=pick)
    assert seen and in_base not in seen[0] and at_bf in seen[0] and gear in seen[0]
    assert g.chars(at_bf).keywords.get("temporary") and not g.chars(in_base).keywords.get("temporary")


def test_modal_spell_needs_only_one_mode_with_targets(db):
    """A modal spell ("Choose one") can be played when one mode's targets can be chosen (CR 355.8): the legality check
    read a spell's compiled code, where every mode's choices follow the mode ask, so all of them were required. Lost to
    the Sands ("Deal 4 to a unit at a battlefield. / Kill a gear.") needed a gear as well as a unit; Mesmerize needed an
    enemy unit as well as a friendly one; Sanction needed an Empowered unit."""
    g = _fresh(db)
    sands = give(g, 0, "Lost to the Sands", db)
    mes = give(g, 0, "Mesmerize", db)
    assert not g._spell_has_targets(0, sands, "hand") and not g._spell_has_targets(0, mes, "hand")
    put(g, db, 0, "Watchful Sentry", ("bf", 0))
    assert g._spell_has_targets(0, sands, "hand") and g._spell_has_targets(0, mes, "hand")
    g = _fresh(db)
    sands = give(g, 0, "Lost to the Sands", db)
    put(g, db, 1, "Tools of Empire", ("base", 1))
    assert g._spell_has_targets(0, sands, "hand")


def test_baccai_witherclaw_and_platewyrm_egg_empowered_text(db):
    """Baccai Witherclaw (partial): "[Empowered] I have +2 [M]. [Empowered] [Deathknell] Channel 2 runes exhausted."
    Platewyrm Egg (partial): "[T]: [Add] [1]. If this is [Empowered], [Add] [2] instead." """
    for emp, gain in ((0, 0), (1, 2)):
        g = _fresh(db)
        b = put(g, db, 0, "Baccai Witherclaw", ("base", 0))
        m0 = _card(db, "Baccai Witherclaw").might
        g.objects[b].empowered = emp
        g.restruct()
        assert g.chars(b).might == m0 + gain
        n = len(g.players[0].runes)
        g.do_kill([b])
        _drive(g)
        assert len(g.players[0].runes) - n == gain
        assert all(g.objects[r].exhausted for r in g.players[0].runes[n:])
    for emp, amount in ((0, 1), (1, 2)):
        g = _fresh(db)
        egg = put(g, db, 0, "Platewyrm Egg", ("base", 0))
        g.objects[egg].exhausted = False
        g.objects[egg].empowered = emp
        g.restruct()
        g.pending = None
        d = g.run()
        act = next(o for o in d.options if o[0] == "activate" and o[1] == egg and
                   g.objects[egg].defn.abilities[o[2]].is_add)
        e0 = g.players[0].energy
        g.choose(act)
        _drive(g)
        assert g.players[0].energy - e0 == amount and g.objects[egg].exhausted


def test_dame_the_despoiler_copies_a_bigger_units_might_when_empowered(db):
    """Dame the Despoiler (keywords only): "[Empowered] When I attack or defend, choose a unit here. Increase my Might to
    its Might this turn, then give me +1 [M] this turn." Not Empowered: nothing."""
    for emp in (0, 1):
        g = _fresh(db)
        dame = put(g, db, 0, "Dame the Despoiler", ("bf", 0))
        big = put(g, db, 1, "Watchful Sentry", ("bf", 0))
        g.add_mod(big, "might", 10, duration="turn")
        g.objects[dame].empowered = emp
        g.restruct()
        target = g.chars(big).might
        m0 = g.chars(dame).might
        g.emit("attack", uid=dame, player=0, loc=("bf", 0))
        _drive(g, pick=lambda d: big if d.kind == "choose" and big in d.options else None)
        assert g.chars(dame).might == (target + 1 if emp else m0)


def test_square_up_repeat_costs_a_discard(db):
    """Square Up (was unscripted): "[Repeat] — Discard 1. Give a unit [Assault 4] this turn." A non-resource Repeat cost
    (CR 820): paying it discards a card and the spell runs again with its own choice."""
    for deck in ("kaisa_void", "sett_the_boss", "reksai_void_burrower", "akali_rogue"):
        g, sp = _spell_setup(db, deck, "Square Up")
        a = put(g, db, 0, "Watchful Sentry", ("base", 0))
        b = put(g, db, 0, "Watchful Sentry", ("base", 0), exclude=(a,))
        g.pending = None
        if ("play", sp) in g.run().options:
            break
    hand = [u for u in g.players[0].hand if u != sp]
    assert hand
    g.choose(("play", sp))
    picks = [a, b]
    asked = []

    def pick(d):
        if d.kind == "yesno" and "Repeat" in str(d.labels or d.info):
            asked.append(1)
            return True
        if d.kind == "choose" and a in d.options and b in d.options:
            return picks.pop(0)
        return None
    _drive(g, pick=pick)
    assert asked
    assert g.keyword_value(a, "assault") == 4 and g.keyword_value(b, "assault") == 4
    assert len([u for u in g.players[0].hand if u != sp]) == len(hand) - 1


def _run_effect(g, db, name, pick, controller=0):
    """Run a spell's target code + effect directly (no play) and answer its decisions with pick(d)."""
    from riftsim.core.vm import Frame, relocate
    ab = next(a for a in _card(db, name).abilities if type(a).__name__ == "SpellEffect")
    ctx = Context(controller, None)
    tc = list(ab.target_code or [])
    g.vm_frames.append(Frame(tc + relocate(ab.code, len(tc)), ctx))
    g.dirty = True
    g.pending = None
    _drive(g, pick=pick)
    return ctx


def test_total_might_groups_are_targets_chosen_as_the_spell_is_played(db):
    """Fox-Fire, Ahri ("Kill any number of units at a battlefield with total Might 4 or less"): the units are targets
    (CR 355.10), but they were picked one at a time as the spell resolved, after both players had passed. They are now
    a group chosen as it is played, every offered group within the total."""
    g, ff = _spell_setup(db, "irelia_blade_dancer", "Fox-Fire, Ahri")
    dog = put(g, db, 1, "Hunting Dog", ("bf", 0))
    r1 = put(g, db, 1, "Legion Rearguard", ("bf", 0))
    r2 = put(g, db, 1, "Legion Rearguard", ("bf", 0), exclude=(r1,))
    groups = []

    def pick(d):
        if d.kind == "choose_location":
            return ("bf", 0)
        if d.kind == "choose_many":
            groups.extend(d.options)
            return (r1, r2)
        return None
    d = g.run()
    assert ("play", ff) in d.options
    g.choose(("play", ff))
    d = _drive(g, pick=pick, stop=lambda d: d.kind == "action" and bool(g.chain))
    assert d is not None and groups, "the units are chosen while the spell is played"
    assert (r1, r2) in groups and all(sum(g.chars(u).might for u in grp) <= 4 for grp in groups)
    assert not any(dog in grp and len(grp) > 1 for grp in groups)
    item = g.chain[-1]
    assert set(item.ctx.vars["__ff"]) == {r1, r2}
    _drive(g, pick=pick)
    assert g.objects[r1].zone == "trash" and g.objects[r2].zone == "trash" and g.objects[dog].zone == "board"


def test_decree_of_discord_tricksy_tentacles_and_shadow_dash(db):
    g = _fresh(db)
    dog = put(g, db, 1, "Hunting Dog", ("bf", 0))                       # Order, 3
    tit = put(g, db, 1, "Undertitan", ("bf", 1))                        # Order, 5
    rg = put(g, db, 1, "Legion Rearguard", ("bf", 0))                   # Fury, 2
    for u, n in ((dog, "Hunting Dog"), (tit, "Undertitan"), (rg, "Legion Rearguard")):
        g.objects[u].defn = _card(db, n)
    g.restruct()
    seen = []

    def pick(d):
        if d.kind == "choose_many":
            seen.append(list(d.options))
            return (tit,) if (tit,) in d.options else None
        return None
    _run_effect(g, db, "Decree of Discord", pick)
    # enemy Order units only, total Might 5 or less: Dog or Undertitan, never both, never the Fury unit
    assert sorted(seen[0], key=len) == [(), (dog,), (tit,)] or set(seen[0]) == {(), (dog,), (tit,)}
    assert g.objects[tit].zone == "hand" and g.objects[dog].zone == "board"

    # Tricksy Tentacles: same controller, total Might 8 or less, all to one location
    big = put(g, db, 1, "Elnuk Herd", ("bf", 1))
    g.objects[big].defn = _card(db, "Elnuk Herd"); g.restruct()
    seen.clear()

    def pick2(d):
        if d.kind == "choose_many":
            seen.append(list(d.options))
            return next(o for o in d.options if set(o) == {dog, rg})
        if d.kind == "choose_location":
            return ("bf", 1)
        return None
    _run_effect(g, db, "Tricksy Tentacles", pick2)
    assert len(seen[0]) == 7 and not any(len(o) == 3 for o in seen[0])        # 3 + 2 + 5 > 8
    assert g.objects[dog].location == ("bf", 1) and g.objects[rg].location == ("bf", 1)

    # Shadow Dash: move an enemy unit to a battlefield where you have units; exactly two of yours there -> +1 each
    g = _fresh(db)
    foe = put(g, db, 1, "Hunting Dog", ("bf", 1))
    m1 = put(g, db, 0, "Undertitan", ("bf", 0))
    m2 = put(g, db, 0, "Undertitan", ("bf", 0), exclude=(m1,))
    for u, n in ((foe, "Hunting Dog"), (m1, "Undertitan"), (m2, "Undertitan")):
        g.objects[u].defn = _card(db, n)
    g.restruct()
    before = {u: g.chars(u).might for u in (m1, m2)}
    locs = []

    def pick3(d):
        if d.kind == "choose_location":
            locs.append(list(d.options))
        return None
    _run_effect(g, db, "Shadow Dash", pick3)
    assert locs == [] or locs[0] == [("bf", 0)]           # only a battlefield where you have units
    assert g.objects[foe].zone == "trash"                 # moved in and lost the combat there
    assert g.chars(m1).might == before[m1] + 1 and g.chars(m2).might == before[m2] + 1


def test_assembly_rig_recycles_a_unit_from_your_trash_as_its_cost(db):
    """Assembly Rig ("[1][Fury], Recycle a unit from your trash, [T]: Play a 3 [M] Mech unit token to your base.") was
    unscripted: the cost phrase "recycle a unit from your trash" wasn't parsed. It is a cost, so the unit is picked
    without targeting (CR 355.10.c), and with no unit in your trash the ability can't be activated (CR 357)."""
    g, rig = _spell_setup(db, "kaisa_void", "Assembly Rig")
    g._to_zone(g.objects[rig], "board", location=("base", 0), controller=0)
    g.objects[rig].exhausted = False
    for u in list(g.players[0].trash):
        g._to_zone(g.objects[u], "deck")
    g.restruct()
    g.pending = None
    d = g.run()
    assert not any(o[0] == "activate" and o[1] == rig for o in d.options)
    dead = next(u for u in g.players[0].deck if g.objects[u].defn.type == "unit")
    g._to_zone(g.objects[dead], "trash"); g.restruct()
    g.pending = None
    d = g.run()
    act = next(o for o in d.options if o[0] == "activate" and o[1] == rig)
    mechs = len([u for u in g.units_at(("base", 0)) if g.objects[u].defn.is_token])
    g.choose(act)
    _drive(g)
    assert g.objects[dead].zone == "deck" and g.players[0].deck[-1] == dead
    assert len([u for u in g.units_at(("base", 0)) if g.objects[u].defn.is_token]) == mechs + 1
    assert g.objects[rig].exhausted


def test_angle_shot_attaches_or_detaches_an_equipment_of_the_units_controller(db):
    g, sp = _spell_setup(db, "kaisa_void", "Angle Shot")
    a = put(g, db, 1, "Legion Rearguard", ("bf", 0))
    b = put(g, db, 1, "Legion Rearguard", ("bf", 0), exclude=(a,))
    mine = put(g, db, 0, "Legion Rearguard", ("bf", 1))
    eq = put(g, db, 1, "Long Sword", ("bf", 0))
    g.objects[eq].defn = _card(db, "Long Sword")
    g.restruct()
    assert g.do_attach(eq, a)
    picked = {}

    def pick(d):
        if d.kind == "choose" and "unit" in d.info.get("sel", ""):
            picked["units"] = list(d.options)
            return b
        if d.kind == "choose" and "gear" in d.info.get("sel", ""):
            picked["gear"] = list(d.options)
            return eq
        return None
    hand = len(g.players[0].hand)
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == sp))
    _drive(g, pick=pick)
    # only units whose controller has an Equipment: not my unit (I control none)
    assert mine not in picked["units"] and b in picked["units"]
    assert g.objects[eq].attached_to == b and len(g.players[0].hand) == hand       # drew 1 for the spell played
    # cast again on the unit it is attached to: detach is offered
    sp2 = give(g, 0, "Angle Shot", db)
    _ready_runes(g, 0)
    modes = []

    def pick2(d):
        if d.kind == "choose" and "unit" in d.info.get("sel", ""):
            return b
        if d.kind == "mode":
            modes.append(list(d.labels))
            return d.options[0]
        return None
    g.pending = None
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == sp2))
    _drive(g, pick=pick2)
    assert modes and "detach it" in modes[0]
    assert g.objects[eq].attached_to is None


def test_called_shot_and_encore_draw_with_the_draw_action(db):
    """Called Shot ("Look at the top 2 cards of your Main Deck. Draw one and recycle the other.") put the card in hand
    without the Draw action, so it didn't count for "when you draw" / "second card each turn" triggers (CR 414.1).
    Encore ("Choose two — ...") was unscripted: two different modes are chosen with their targets as it is played."""
    g = _fresh(db)
    g.turn_memo[("draws", 0)] = 0
    top2 = list(g.players[0].deck[:2])

    def pick(d):
        if d.kind == "pick":
            return top2[1] if top2[1] in d.options else None
        return None
    _run_effect(g, db, "Called Shot", pick)
    assert g.objects[top2[1]].zone == "hand" and g.players[0].deck[-1] == top2[0]
    assert g.turn_memo[("draws", 0)] == 1

    # Encore: modes are pairs of two different modes; "deal 2 + look at 2, draw 1"
    foe = put(g, db, 1, "Legion Rearguard", ("bf", 0))
    g.objects[foe].defn = _card(db, "Legion Rearguard"); g.restruct()
    labels = []

    def pick2(d):
        if d.kind == "mode":
            labels.extend(d.labels)
            return d.options[d.labels.index("deal 2 to a unit + look at 2, draw 1")]
        if d.kind == "choose":
            return foe if foe in d.options else None
        return None
    _run_effect(g, db, "Encore", pick2)
    assert len(labels) == 6 and all(" + " in l for l in labels)
    assert g.objects[foe].zone == "trash"                 # 2 damage kills the 2 [M] Rearguard
    assert g.turn_memo[("draws", 0)] == 2


def test_guerilla_warfare_returns_hidden_cards_and_hides_ignore_costs_this_turn(db):
    """Guerilla Warfare, Teemo: "Return up to two cards with [Hidden] from your trash to your hand. You can hide ignoring
    costs this turn." The trash cards are targets (CR 355.10.a); afterwards hiding (CR 811.1.b, normally [A]) is free."""
    g = _fresh(db)
    put(g, db, 0, "Shipyard Skulker", ("bf", 1))
    g.set_bf_controller(1, 0)
    ps = g.players[0]
    for r in list(ps.runes):                # no runes to pay [A] with (recycling an exhausted rune still adds Power)
        ps.runes.remove(r)
        ps.rune_deck.append(r)
        g.objects[r].zone = "rune_deck"
    ps.energy, ps.power = 0, []
    cards = [give(g, 0, n, db) for n in ("Block", "Hidden Blade", "Consult the Past")]
    for u in cards:
        g._to_zone(g.objects[u], "trash")
    g.bump()
    assert not g.can_pay(0, 0, ["any"], purpose={"kind": "hide"})
    assert not [o for o in g.legal_actions(0) if o[0] == "hide"]
    seen = []

    def pick(d):
        if d.kind != "choose_many":
            return None
        seen.append(d.kind)
        return next(o for o in d.options if isinstance(o, tuple) and set(o) == set(cards[:2]))
    _run_effect(g, db, "Guerilla Warfare, Teemo", pick)
    assert seen == ["choose_many"]
    assert set(cards[:2]) <= set(g.players[0].hand) and g.objects[cards[2]].zone == "trash"
    hides = [o for o in g.legal_actions(0) if o[0] == "hide"]
    assert ("hide", cards[0], 1) in hides and ("hide", cards[1], 1) in hides
    d = g.run()
    assert d.kind == "action" and d.player == 0
    g.choose(("hide", cards[0], 1))
    d = g.run()
    assert g.objects[cards[0]].zone == "facedown"


def test_mystic_vortex_reaction_cards_cost_power_more_during_showdowns_here(db):
    """Mystic Vortex: "During showdowns here, cards with [Reaction] cost [A] more to play." A cost increase (CR 356.3)
    that applies only while a showdown (or combat) is at this battlefield and only to cards with Reaction."""
    g = _fresh(db)
    g.objects[g.battlefields[0].uid].defn = _card(db, "Mystic Vortex")
    g.restruct()
    react = give(g, 0, "Consult the Past", db)
    action = give(g, 0, "Block", db)
    assert g.card_cost(0, react, "hand") == (4, [])           # no showdown: printed cost
    g.showdown = {"bf": 1, "combat": False, "opened_by": 0, "passes": 0, "trigger_chain": False, "acted": False}
    g.bump()
    assert g.card_cost(0, react, "hand") == (4, [])           # a showdown elsewhere
    g.showdown["bf"] = 0
    g.bump()
    assert g.card_cost(0, react, "hand") == (4, ["any"])      # during a showdown here: [A] more
    assert g.card_cost(1, react, "hand") == (4, ["any"])      # for every player
    assert g.card_cost(0, action, "hand") == (2, [])          # an Action card is unaffected


def test_stargazer_flow_spells_from_your_trash_cost_two_less_to_a_minimum_of_one(db):
    """Stargazer: "Spells with [Flow] you play from your trash cost [2] less, to a minimum of [1]." A discount
    (CR 356.4) on the Flow cost (829.1); a Flow cost of [2] only drops to [1]. Not for the opponent, not from hand."""
    g = _fresh(db)
    put(g, db, 0, "Stargazer", ("base", 0))
    mine = {n: give(g, 0, n, db) for n in ("Onslaught", "Dredge Up", "Death Mark")}
    theirs = give(g, 1, "Onslaught", db)
    for u in list(mine.values()) + [theirs]:
        g._to_zone(g.objects[u], "trash")
    g.restruct()
    assert g.card_cost(0, mine["Onslaught"], "trash") == (2, [])          # Flow [4] -> [2]
    assert g.card_cost(0, mine["Dredge Up"], "trash") == (1, [])          # Flow [2] -> [1], not [0]
    assert g.card_cost(0, mine["Death Mark"], "trash") == (1, ["any", "any"])   # Flow [1][A][A]: already at [1]
    assert g.card_cost(1, theirs, "trash") == (4, [])                     # not the opponent's Flow spells
    hand = give(g, 0, "Onslaught", db)
    assert g.card_cost(0, hand, "hand")[0] == 4                           # not from hand


def test_heisho_ignores_deflect_for_spells_choosing_something_there(db):
    """Heisho, Shell of the World: "Players ignore [Deflect] while paying for spells and abilities choosing something
    here." With one Fury rune Hextech Ray ([1][Fury]) can't also pay Vex, Apathetic's [Deflect] (CR 809, 355.16), but
    Vex standing at Heisho can be chosen and no tax is paid."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    g.objects[g.battlefields[0].uid].defn = _card(db, "Heisho, Shell of the World")
    g.restruct()
    _set_runes(g, db, 0, [("fury", False)])
    vx = put(g, db, 1, "Vex, Apathetic", ("bf", 1))
    hr = give(g, 0, "Hextech Ray", db)
    g.pending = None
    assert ("play", hr) not in g.run().options             # Vex elsewhere: the tax can't be paid on top of the cost
    vx2 = put(g, db, 1, "Vex, Apathetic", ("bf", 0))
    g.pending = None
    d = g.run()
    assert ("play", hr) in d.options                        # Vex at Heisho: Deflect ignored
    offered = []

    def pick(d):
        if d.kind == "choose":
            offered.extend(d.options)
            return vx2 if vx2 in d.options else None
    g.choose(("play", hr))
    _drive(g, pick)
    assert vx not in offered                                # (a single legal target is chosen without asking)
    assert g.objects[vx2].damage == 3 or g.objects[vx2].zone != "board"
    assert g.objects[vx].damage == 0 and g.objects[hr].zone == "trash"


def test_dreaming_tree_draws_the_first_time_each_turn_a_player_chooses_their_unit_there_with_a_spell(db):
    """The Dreaming Tree: "When a player chooses a friendly unit here with a spell for the first time each turn, they
    draw 1." Choosing an enemy unit there or a friendly unit elsewhere draws nothing; the first spell choosing a
    friendly unit there draws 1 for its caster (CR 355.6, 383.1.b) and a second one that turn doesn't."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    g.objects[g.battlefields[0].uid].defn = _card(db, "The Dreaming Tree")
    g.restruct()
    _set_runes(g, db, 0, [("fury", False)] * 12)
    foe = put(g, db, 1, "Vex, Apathetic", ("bf", 0))
    away = put(g, db, 0, "Vex, Apathetic", ("bf", 1))
    mine = put(g, db, 0, "Vex, Apathetic", ("bf", 0))
    rays = [give(g, 0, "Hextech Ray", db) for _ in range(4)]
    g.pending = None
    hand = g.players[0].hand

    def cast(ray, target):
        n = len(hand)
        g.pending = None
        g.run()
        g.choose(("play", ray))
        _drive(g, lambda d: target if d.kind == "choose" and target in d.options else None)
        assert g.objects[ray].zone == "trash"
        return len(hand) - (n - 1)                         # cards drawn
    assert cast(rays[0], foe) == 0                         # an enemy unit there
    assert cast(rays[1], away) == 0                        # a friendly unit elsewhere
    assert cast(rays[2], mine) == 1                        # first friendly unit there: draw 1
    assert cast(rays[3], mine) == 0                        # not the first time this turn


def test_a_unit_played_from_face_down_after_the_combat_result_stages_a_new_combat(db):
    """After the combat result (P0 won), "When you win a combat, draw 1" (Draven legend) opens a chain and the defender
    flips Tornado Warrior from face down to that battlefield. Nobody can establish control with units of both players
    there (CR 468.5, 190.3.b: it stays Contested) and units of two opposing players stage a combat (CR 463), so a new
    combat follows. The engine cleared Contested and left both players' units there in the main phase."""
    draven = Deck.load(str(ROOT / "data/decks/tournament/draven_executioner.json"), db)
    g = main_phase(db, [draven, _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    big = put(g, db, 0, "Vex, Apathetic", ("base", 0))
    small = put(g, db, 1, "Forecaster", ("bf", 0))
    g.set_bf_controller(0, 1)
    tw = give(g, 1, "Tornado Warrior", db)
    assert g.do_hide(1, tw, ("bf", 0))
    g.objects[tw].facedown_turn = g.turn - 1
    g.restruct()
    combats = []
    emit = g.emit

    def spy(kind, **kw):
        if kind == "combat_result":
            combats.append(kw.get("winner"))
        return emit(kind, **kw)
    g.emit = spy
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (big,) and o[2] == ("bf", 0)))

    def pick(d):
        if d.kind == "action" and d.player == 1 and combats and g.objects[tw].zone == "facedown":
            flip = [o for o in d.options if o[0] == "play" and o[1] == tw]
            if flip:
                return flip[0]
        return None
    _drive(g, pick)
    assert g.objects[small].zone == "trash" and g.objects[tw].zone != "facedown"
    assert len(combats) == 2 and combats[0] == 0              # the late arrival was fought
    ctl = {g.objects[u].controller for u in g.units_at(("bf", 0))}
    assert len(ctl) <= 1


def test_black_market_each_player_may_draw_once_on_their_turn_even_without_control(db):
    """Black Market: "[A][A]: Draw 1. Each player may use this ability once on their turn (even if they don't control
    this battlefield)." The player who doesn't control it may use it on their own turn, once, paying [A][A]; it isn't
    offered on the opponent's turn or a second time that turn."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    bm = g.battlefields[0].uid
    g.objects[bm].defn = _card(db, "Black Market")
    g.restruct()
    g.set_bf_controller(0, 1)                               # P1 controls it; P0 (the turn player) doesn't
    _set_runes(g, db, 0, [("fury", False)] * 4)
    g.pending = None
    use = ("activate", bm, 0)
    d = g.run()
    assert d.player == 0 and use in d.options
    n, runes = len(g.players[0].hand), len(g.players[0].runes)
    g.choose(use)
    _drive(g)
    assert len(g.players[0].hand) == n + 1                  # drew 1
    assert len(g.players[0].runes) == runes - 2             # [A][A]: two runes recycled
    g.pending = None
    assert use not in g.run().options                       # once on their turn
    ab = g.abilities(bm)[0]
    assert not g._can_activate(1, bm, 0, ab)                # not on the opponent's turn
    g.choose(("end_turn",))
    d = _drive(g, stop=lambda d: g.turn_player == 1 and d.kind == "action" and not g.chain)
    _set_runes(g, db, 1, [("calm", False)] * 4)
    g.pending = None
    assert use in g.run().options                           # its controller may use it on their turn too


def test_piltovan_forge_makes_the_first_friendly_gear_ability_each_turn_cost_one_less(db):
    """Piltovan Forge: "While you control this battlefield, the first friendly gear activated ability played each turn
    costs [1] less." With no runes, The Syren's "[1], [T]: Move a friendly unit at a battlefield to your base" can be
    activated only while you control the Forge, and a second Syren that turn costs its full [1]."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    forge = g.battlefields[0].uid
    g.objects[forge].defn = _card(db, "Piltovan Forge")
    g.restruct()
    _set_runes(g, db, 0, [])
    s1 = put(g, db, 0, "The Syren", ("base", 0))
    s2 = put(g, db, 0, "The Syren", ("base", 0))
    u = put(g, db, 0, "Forecaster", ("bf", 1))
    put(g, db, 0, "Forecaster", ("bf", 1))
    g.set_bf_controller(0, 1)
    g.pending = None
    opts = g.run().options
    assert ("activate", s1, 0) not in opts                 # the opponent controls the Forge: [1] can't be paid
    g.set_bf_controller(0, 0)
    g.pending = None
    opts = g.run().options
    assert ("activate", s1, 0) in opts and ("activate", s2, 0) in opts
    g.choose(("activate", s1, 0))
    _drive(g, lambda d: u if d.kind == "choose" and u in d.options else None)
    assert g.objects[u].location == ("base", 0)
    g.pending = None
    assert ("activate", s2, 0) not in g.run().options      # only the first one each turn
    _set_runes(g, db, 0, [("fury", False)])
    assert ("activate", s2, 0) in g.run().options          # its full [1] can be paid


def test_alpha_wildclaw_shields_weaker_friendly_units_there_from_enemy_choices(db):
    """Alpha Wildclaw: "Your units here with less Might than me can't be chosen by enemy spells and abilities." An enemy
    Hextech Ray can choose Wildclaw itself and its controller's units elsewhere, but not its weaker units at its
    battlefield; the caster's own unit there can still be chosen."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    _set_runes(g, db, 0, [("fury", False)] * 4)
    wc = put(g, db, 1, "Alpha Wildclaw", ("bf", 0))
    shielded = put(g, db, 1, "Forecaster", ("bf", 0))
    elsewhere = put(g, db, 1, "Forecaster", ("bf", 1))
    mine = put(g, db, 0, "Forecaster", ("bf", 0))
    hr = give(g, 0, "Hextech Ray", db)
    g.pending = None
    g.run()
    g.choose(("play", hr))
    offered = []

    def pick(d):
        if d.kind == "choose" and not offered:
            offered.extend(d.options)
            return elsewhere
        return None
    _drive(g, pick)
    assert wc in offered and elsewhere in offered and mine in offered
    assert shielded not in offered


def test_firebrand_raider_stops_every_players_units_readying_in_the_awaken_phase(db):
    """Firebrand Raider: "Units don't ready during the Awaken Phase." With P0's Raider on the board, P1's exhausted
    unit stays exhausted at the start of P1's turn, while P1's runes still ready (they are not units)."""
    g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
    _clear_bfs(g, db)
    put(g, db, 0, "Firebrand Raider", ("base", 0))
    cat = put(g, db, 1, "Fretful Feline", ("base", 1))
    g.objects[cat].exhausted = True
    for r in g.players[1].runes:
        g.objects[r].exhausted = True
    g.restruct()
    g.run()
    g.choose(("end_turn",))
    _drive(g, stop=lambda d: g.turn_player == 1 and g.phase == "main" and d.kind == "action" and not g.chain)
    assert g.objects[cat].exhausted
    assert not any(g.objects[r].exhausted for r in g.players[1].runes)


def test_demacian_standard_gives_one_of_the_units_attacking_together_plus_two(db):
    """Demacian Standard: "When one or more friendly units attack here, give one of them +2 [M] this turn." Two units
    attacking together trigger it once; the target is one of them (not the defender, not a unit elsewhere)."""
    g = main_phase(db, [_deck(db, "sett_the_boss"), _deck(db, "kennen_tempest")])
    _clear_bfs(g, db)
    std = put(g, db, 0, "Demacian Standard", ("bf", 0))
    a1 = put(g, db, 0, "Forecaster", ("base", 0))
    a2 = put(g, db, 0, "Forecaster", ("base", 0))
    home = put(g, db, 0, "Forecaster", ("base", 0))
    foe = put(g, db, 1, "Forecaster", ("bf", 0))
    assert g.objects[std].controller == 0
    base = g.chars(a2).might
    g.pending = None
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and set(o[1]) == {a1, a2} and o[-1] == ("bf", 0)))
    offered = []

    def pick(d):
        if d.kind == "choose" and a2 in d.options:
            offered.append(list(d.options))
            return a2
        return None
    _drive(g, pick, stop=lambda d: g.objects[a2].mods and offered)
    assert len(offered) == 1 and set(offered[0]) == {a1, a2}
    assert g.chars(a2).might == base + 2 and g.chars(a1).might == base
    assert home not in offered[0] and foe not in offered[0]


def test_undying_loyalty_costs_two_less_when_it_chooses_a_poro(db):
    """Undying Loyalty ([2][Order]): "This costs [2] less if you choose a Bird, Cat, Dog, or Poro. Play a unit with cost
    no more than [2] and no more than [A] from your trash, ignoring its cost." With one Order rune it is playable only
    by choosing the Poro (CR 355.16); with three runes either unit can be chosen and the full cost is paid for the
    Forecaster, [Order] only for the Poro."""
    def setup(runes):
        g = _fresh(db, "kennen_tempest")
        poro, fc = give(g, 0, "Pouty Poro", db), give(g, 0, "Forecaster", db)
        for u in (poro, fc):
            g._to_zone(g.objects[u], "trash")
        ul = give(g, 0, "Undying Loyalty", db)
        _set_runes(g, db, 0, runes)
        g.restruct()
        return g, poro, fc, ul

    for runes, want in (([("order", False)], "poro"), ([("order", False)] * 3, "fc"), ([("order", False)] * 3, "poro")):
        g, poro, fc, ul = setup(runes)
        d = g.run()
        assert ("play", ul) in d.options
        g.choose(("play", ul))
        offered = []
        pick_u = poro if want == "poro" else fc

        def pick(d):
            if d.kind == "choose" and pick_u in d.options and not offered:
                offered.extend(d.options)
                return pick_u
            return None
        _drive(g, pick)
        if len(runes) == 1:
            assert not offered and g.objects[fc].zone == "trash"     # the Poro is the only legal choice
        else:
            assert fc in offered and poro in offered
        assert g.objects[pick_u].zone == "board"
        pay = [e for e in g.events if e.get("kind") == "pay" and e.get("player") == 0 and e.get("power")][-1]
        assert (pay["energy"], list(pay["power"])) == ((0 if want == "poro" else 2), ["order"]), (runes, want, pay)


def test_gutter_palace_wins_with_exactly_four_cards_and_four_units_at_battlefields(db):
    """Gutter Palace: "At the start of your Beginning Phase, if you have exactly 4 cards in hand and exactly 4 units at
    battlefields, you win the game." P1 has 4 units at battlefields: with 4 cards in hand P1 wins as their turn starts,
    with 5 cards nothing happens."""
    for hand, wins in ((4, True), (5, False)):
        g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
        _clear_bfs(g, db)
        put(g, db, 1, "Gutter Palace", ("base", 1))
        for i in range(4):
            put(g, db, 1, "Forecaster", ("bf", i % 2))
        p1 = g.players[1]
        while len(p1.hand) > hand:
            g._to_zone(g.objects[p1.hand[0]], "trash")
        while len(p1.hand) < hand:
            give(g, 1, "Forecaster", db)
        g.restruct()
        g.run()
        g.choose(("end_turn",))
        _drive(g, stop=lambda d: g.turn_player == 1 and g.phase == "main" and d.kind == "action" and not g.chain)
        assert (g.winner == 1) == wins, (hand, g.winner, g.reason)


def test_shard_of_undoing_first_beginning_phase_death_makes_each_opponent_kill_a_unit(db):
    """Shard of Undoing: "The first time a friendly unit dies during your Beginning Phase each turn, each opponent must
    kill one of their units." Two [Temporary] Sprites of P1 die together as P1's Beginning Phase starts: one instance
    (CR 383.1.b), so P0 kills exactly one of their two units. Without the Shard nothing of P0's dies."""
    for shard in (True, False):
        g = main_phase(db, [_deck(db, "riven_exile"), _deck(db, "vex_gloomist")])
        _clear_bfs(g, db)
        if shard:
            put(g, db, 1, "Shard of Undoing", ("base", 1))
        sprites = [put(g, db, 1, "Sprite", ("base", 1)) for _ in range(2)]
        mine = [put(g, db, 0, "Forecaster", ("base", 0)) for _ in range(2)]
        g.restruct()
        g.run()
        g.choose(("end_turn",))
        _drive(g, stop=lambda d: g.turn_player == 1 and g.phase == "main" and d.kind == "action" and not g.chain)
        assert all(g.objects[u].zone == "trash" for u in sprites)
        alive = [u for u in mine if g.objects[u].zone == "board"]
        assert len(alive) == (1 if shard else 2), (shard, [g.objects[u].zone for u in mine])


def test_safety_inspector_each_player_kills_a_unit_unless_the_additional_cost_was_paid(db):
    """Safety Inspector: "You may spend 3 XP as an additional cost to play me. When you play me, each player must kill one
    of their units. If you paid my additional cost, you don't kill a unit this way." Unpaid: P0 kills its Forecaster and
    P1 one of its two units. Paid (3 XP spent): P0 keeps its Forecaster, P1 still kills one. With 0 XP the additional
    cost isn't offered (it was, and choosing it counted as paid without spending anything)."""
    for paid in (False, True):
        g = _fresh(db, "kennen_tempest")
        fc = put(g, db, 0, "Forecaster", ("base", 0))
        theirs = [put(g, db, 1, "Forecaster", ("base", 1)) for _ in range(2)]
        si = give(g, 0, "Safety Inspector", db)
        g.players[0].xp = 3 if paid else 0
        _set_runes(g, db, 0, [("order", False)] * 6)
        g.restruct()
        d = g.run()
        assert ("play", si, ("base", 0)) in d.options
        g.choose(("play", si, ("base", 0)))
        offered = []

        def pick(d):
            if d.kind == "yesno" and d.player == 0 and not offered:
                offered.append(True)       # the additional cost is offered only with 3 XP
                return paid
            if d.kind == "choose" and fc in d.options:
                return fc
            return None
        _drive(g, pick)
        assert g.objects[si].zone == "board"
        assert (g.objects[fc].zone == "board") == paid, (paid, g.objects[fc].zone)
        assert sum(g.objects[u].zone == "board" for u in theirs) == 1
        assert g.players[0].xp == 0 and bool(offered) == paid


def test_atakhan_attack_makes_the_defender_kill_one_of_their_units_here(db):
    """Atakhan: "When I attack, the defender must kill one of their units here." P1 has a unit at the attacked
    battlefield and one in base: only the one here dies, killed by the trigger before combat damage."""
    g = _fresh(db, "kennen_tempest")
    at = put(g, db, 0, "Atakhan", ("base", 0))
    here = put(g, db, 1, "Forecaster", ("bf", 0))
    base = put(g, db, 1, "Forecaster", ("base", 1))
    g.restruct()
    d = g.run()
    mv = next(o for o in d.options if o[0] == "move" and at in (o[1] if isinstance(o[1], (list, tuple)) else [o[1]])
              and o[-1] == ("bf", 0))
    g.choose(mv)
    _drive(g)
    assert g.objects[base].zone == "board"
    assert g.objects[here].zone == "trash"
    # killed by the trigger, before combat damage (Atakhan's 7 [M] would kill it in combat too)
    i = next(i for i, e in enumerate(g.events) if e.get("kind") == "die" and e.get("uid") == here)
    start = max(j for j, e in enumerate(g.events) if e.get("kind") == "event:combat_start")
    end = next(j for j, e in enumerate(g.events) if j > start and e.get("kind") == "combat_result")
    assert start < i < end
    assert not any("damage" in str(e.get("kind")) for e in g.events[start:end])


def test_conscription_takes_a_bigger_unit_only_when_5_xp_were_spent(db):
    """Conscription: "You may spend 5 XP as an additional cost to play this. Choose an enemy unit at a battlefield with
    3 [M] or less. If you paid the additional cost, choose any enemy unit at a battlefield instead. Take control of it,
    exhaust it, and recall it." With only a 4 [M] enemy at a battlefield it is playable with 5 XP (and then takes it to
    P0's base, exhausted), not with 0 XP; a 2 [M] enemy can be taken without paying."""
    def setup(xp, name):
        g = _fresh(db, "kennen_tempest")
        u = put(g, db, 1, name, ("bf", 0))
        cs = give(g, 0, "Conscription", db)
        g.players[0].xp = xp
        _set_runes(g, db, 0, [("chaos", False)] * 7)
        g.restruct()
        return g, u, cs

    g, u, cs = setup(0, "Momentary Companion")
    assert ("play", cs) not in g.run().options
    for xp, name in ((5, "Momentary Companion"), (0, "Forecaster")):
        g, u, cs = setup(xp, name)
        assert ("play", cs) in g.run().options
        g.choose(("play", cs))
        _drive(g, lambda d: True if d.kind == "yesno" and d.player == 0 else None)
        o = g.objects[u]
        assert (o.controller, o.location, o.exhausted) == (0, ("base", 0), True), (name, o.controller, o.location)
        assert g.players[0].xp == 0
    # 5 XP but the cost declined: only the 3 [M] or less unit can be chosen
    g, big, cs = setup(5, "Momentary Companion")
    small = put(g, db, 1, "Forecaster", ("bf", 1))
    g.restruct()
    g.run()
    g.choose(("play", cs))
    seen = []
    _drive(g, lambda d: False if d.kind == "yesno" and d.player == 0 else (seen.append(d.options) if d.kind == "choose" else None))
    assert not seen and g.objects[small].controller == 0 and g.objects[big].controller == 1 and g.players[0].xp == 5


def _clear_own_board(g, p):
    for uid, o in list(g.objects.items()):
        if o.zone == "board" and o.controller == p and o.location and o.location[0] in ("base", "bf") \
                and (g.is_unit(uid) or o.defn.type == "gear"):
            g._to_zone(o, "trash")


def test_spirit_of_the_forge_gets_the_returned_gears_energy_cost(db):
    """Spirit of the Forge: "You may return a friendly gear to its owner's hand as an additional cost to play me. When
    you play me, if you paid the additional cost, ready me and give me +[M] this turn equal to the Energy cost of the gear
    you returned." Returning Hunting Blind ([4]) makes it a ready 8 [M] unit; with no gear the cost isn't offered."""
    for with_gear in (True, False):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        hb = put(g, db, 0, "Hunting Blind", ("base", 0)) if with_gear else None
        sf = give(g, 0, "Spirit of the Forge", db)
        _set_runes(g, db, 0, [("mind", False)] * 7)
        g.restruct()
        d = g.run()
        g.choose(next(o for o in d.options if o[:2] == ("play", sf)))
        asked = []
        _drive(g, lambda d: (asked.append(1) or True) if d.kind == "yesno" and d.player == 0 else None)
        o = g.objects[sf]
        assert o.zone == "board" and bool(asked) == with_gear
        if with_gear:
            assert g.objects[hb].zone == "hand"
            assert (o.exhausted, g.chars(sf).might) == (False, 8)
        else:
            assert (o.exhausted, g.chars(sf).might) == (True, 4)


def test_optional_pick_cost_is_not_offered_or_paid_with_nothing_to_pick(db):
    """Shimmering Swimmer (Rek'Sai list): "You may kill a friendly unit or gear as an additional cost to play me. When you
    play me, if you paid the additional cost, deal 2 to a unit." With no friendly unit or gear on the board the cost was
    offered, and yes counted as paid with nothing killed, so it dealt 2 for free. Now it isn't offered."""
    g = _fresh(db, "kennen_tempest")
    _clear_own_board(g, 0)
    put(g, db, 1, "Forecaster", ("base", 1))
    sw = give(g, 0, "Shimmering Swimmer", db)
    _set_runes(g, db, 0, [("fury", False)] * 4)
    g.restruct()
    d = g.run()
    g.choose(next(o for o in d.options if o[:2] == ("play", sw)))
    asked = []
    _drive(g, lambda d: (asked.append(d.kind) or True) if d.kind == "yesno" else None)
    assert not asked and g.objects[sw].zone == "board" and g.objects[sw].damage == 0
    assert not any(e.get("kind") == "deal" for e in g.events[-20:])


def test_altar_of_blood_lets_each_dying_units_controller_pay_to_recall_it_in_combat(db):
    """Altar of Blood: "If a unit here would die during combat, its controller may pay [A][A][A] to heal it, exhaust it,
    and recall it instead." Two 2 [M] Forecasters trade at the Altar: each controller (not the battlefield's, which has
    none) is asked for their own unit; P0 pays and keeps a healed, exhausted Forecaster in base, P1 declines. A unit
    dying there outside combat isn't offered the replacement."""
    g = _fresh(db, "kennen_tempest")
    g.objects[g.battlefields[0].uid].defn = _card(db, "Altar of Blood")
    _clear_own_board(g, 0)
    mine = put(g, db, 0, "Forecaster", ("base", 0))
    theirs = put(g, db, 1, "Forecaster", ("bf", 0))
    _set_runes(g, db, 0, [("chaos", False)] * 3)
    _set_runes(g, db, 1, [("calm", False)] * 3)
    g.restruct()
    d = g.run()
    mv = next(o for o in d.options if o[0] == "move" and mine in (o[1] if isinstance(o[1], (list, tuple)) else [o[1]])
              and o[-1] == ("bf", 0))
    g.choose(mv)
    asked = []

    def pick(d):
        if d.kind == "optional_replacement":
            asked.append((d.player, d.info["uid"]))
            return d.options[1] if d.player == 0 else "decline"
        return None
    _drive(g, pick)
    assert sorted(asked) == [(0, mine), (1, theirs)]
    o = g.objects[mine]
    assert (o.zone, o.location, o.exhausted, o.damage) == ("board", ("base", 0), True, 0)
    assert g.objects[theirs].zone == "trash"
    assert all(g.objects[r].exhausted for r in g.players[0].runes)
    assert not any(g.objects[r].exhausted for r in g.players[1].runes)
    # outside combat: no offer, the unit dies
    other = put(g, db, 1, "Forecaster", ("bf", 0))
    g.restruct()
    assert g.combat is None
    g.do_kill([other], None)
    assert g.objects[other].zone == "trash"


def test_cursed_sarcophagus_banishes_trash_units_and_plays_them_paying_costs(db):
    """Cursed Sarcophagus: "When you play this, banish all units from your trash. [T]: Play a unit banished with this.
    (You must pay its costs.)" Its play trigger banishes P0's two trash units (not the spell there); [T] plays one of
    them, paying its [2]; a unit that reaches the banishment another way or the trash later is never a pick, and with
    no rune left to pay the ability isn't offered."""
    g = _fresh(db, "kennen_tempest")
    _clear_own_board(g, 0)
    for u in list(g.players[0].trash):
        g._to_zone(g.objects[u], "deck")
    a, b = give(g, 0, "Forecaster", db), give(g, 0, "Forecaster", db)
    sp = give(g, 0, "Conscription", db)
    for u in (a, b, sp):
        g._to_zone(g.objects[u], "trash")
    other = give(g, 0, "Forecaster", db)
    g._to_zone(g.objects[other], "banish")
    sar = give(g, 0, "Cursed Sarcophagus", db)
    _set_runes(g, db, 0, [("chaos", False)] * 6)
    g.restruct()
    assert ("play", sar, ("base", 0)) in g.run().options
    g.choose(("play", sar, ("base", 0)))
    _drive(g, stop=lambda d: d.player == 0 and d.kind == "action" and not g.chain)
    assert g.objects[sar].zone == "board"
    assert (g.objects[a].zone, g.objects[b].zone, g.objects[sp].zone) == ("banish", "banish", "trash")
    late = give(g, 0, "Forecaster", db)
    g._to_zone(g.objects[late], "trash")
    g.restruct()
    d = g.run()
    act = [o for o in d.options if o[0] == "activate" and o[1] == sar]
    assert act
    g.choose(act[0])
    picks = []

    def pick(d):
        if d.kind == "choose" and d.player == 0:
            picks.append(set(d.options))
            return a if a in d.options else None
        return None
    _drive(g, pick, stop=lambda d: d.player == 0 and d.kind == "action" and not g.chain)
    assert picks and picks[0] == {a, b}
    assert g.objects[a].zone == "board" and g.objects[b].zone == "banish"
    assert sum(1 for r in g.players[0].runes if not g.objects[r].exhausted) == 0
    # the Sarcophagus is exhausted; readied with no runes left, b can't be paid for
    g.objects[sar].exhausted = False
    g.bump()
    assert not [o for o in g.run().options if o[0] == "activate" and o[1] == sar]


def test_dockside_lock_up_banishes_a_unit_here_and_plays_it_when_you_hold(db):
    """Dockside Lock-Up: "[Deploy] When you play this, banish a unit here. When you hold here, kill this to play the
    banished card, ignoring its cost. (Tokens aren't cards.)" Deployed to P0's battlefield, it banishes a chosen unit
    there; at P0's next hold it dies and P0 plays that card for free. A banished token leaves nothing to play, but the
    Lock-Up is still killed as the cost."""
    for token in (False, True):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        bf = g.battlefields[0]
        bf.controller = 0
        keep = put(g, db, 0, "Forecaster", ("bf", 0))
        if token:
            g.play_token(0, "Recruit", ("bf", 0)) if hasattr(g, "play_token") else None
            victim = next(u for u, o in g.objects.items() if o.zone == "board" and o.defn.is_token
                          and o.location == ("bf", 0))
        else:
            victim = put(g, db, 0, "Momentary Companion", ("bf", 0))
        lock = give(g, 0, "Dockside Lock-Up", db)
        _set_runes(g, db, 0, [("order", False)] * 8)
        g.restruct()
        d = g.run()
        assert ("play", lock, ("bf", 0)) in d.options
        g.choose(("play", lock, ("bf", 0)))
        picks = []

        def pick(d):
            if d.kind == "choose" and d.player == 0 and victim in d.options:
                picks.append(set(d.options))
                return victim
            if d.kind == "choose_location" and d.player == 0:
                return ("base", 0)
            return None
        _drive(g, pick, stop=lambda d: d.player == 0 and d.kind == "action" and not g.chain and g.combat is None
               and g.showdown is None)
        assert picks and {keep, victim} <= picks[0]
        assert g.objects[lock].zone == "board" and g.objects[keep].zone == "board"
        assert g.objects[victim].zone == ("gone" if token else "banish") or (token and g.objects[victim].zone is None)
        g.choose(("end_turn",))
        _drive(g, lambda d: pick(d) or (("end_turn",) if ("end_turn",) in d.options and not g.chain else None),
               stop=lambda d: g.turn_player == 0 and g.phase == "main" and d.kind == "action" and not g.chain)
        assert g.objects[lock].zone == "trash"
        if not token:
            o = g.objects[victim]
            assert (o.zone, o.controller, o.location) == ("board", 0, ("base", 0))


def test_unlicensed_armory_lets_the_chosen_unit_be_recalled_once_for_fury(db):
    """Unlicensed Armory: "Discard 1, [T]: Choose a friendly unit. The next time it dies this turn, you may pay [Fury] to
    recall it exhausted instead." The chosen Forecaster at a battlefield is killed: its controller pays one Fury (recycling its
    rune) and it is recalled exhausted and healed; killed again the same turn it dies (the effect was used up). Without Fury to
    pay, nothing is offered."""
    for fury in (True, False):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        arm = put(g, db, 0, "Unlicensed Armory", ("base", 0))
        u = put(g, db, 0, "Forecaster", ("bf", 0))
        give(g, 0, "Conscription", db)
        _set_runes(g, db, 0, [("fury" if fury else "calm", False)])
        g.restruct()
        hand = len(g.players[0].hand)
        d = g.run()
        act = [o for o in d.options if o[0] == "activate" and o[1] == arm]
        assert act
        g.choose(act[0])
        _drive(g, lambda d: u if d.kind == "choose" and u in d.options else
               (d.options[0] if d.kind == "choose" and d.player == 0 else None))
        assert len(g.players[0].hand) == hand - 1 and g.objects[arm].exhausted
        g.objects[u].damage = 9
        g.dirty, g.pending = True, None
        asked = []

        def pick(d):
            if d.kind == "optional_replacement":
                asked.append(d.player)
                return d.options[1]
            return None
        _drive(g, pick)
        o = g.objects[u]
        if not fury:
            assert not asked and o.zone == "trash"
            continue
        assert asked == [0]
        assert (o.zone, o.location, o.exhausted, o.damage) == ("board", ("base", 0), True, 0)
        assert not g.players[0].runes                      # the Fury rune was recycled for its Power
        _set_runes(g, db, 0, [("fury", False)])
        g.objects[u].damage = 9
        g.dirty, g.pending = True, None
        _drive(g, pick)
        assert asked == [0] and g.objects[u].zone == "trash"


def test_kato_the_arm_gives_another_friendly_unit_his_keywords_and_might(db):
    """Kato the Arm (errata): "[Deflect] When I move to a battlefield, give another friendly unit my keywords and +[M]
    equal to my Might this turn." Kato, given [Assault 2] and +1 [M] this turn, moves to a battlefield: the other
    friendly unit is a target (Kato can't be picked) and gets [Deflect], [Assault 2] and +Kato's Might until the end of
    the turn."""
    g = _fresh(db, "kennen_tempest")
    _clear_own_board(g, 0)
    _clear_own_board(g, 1)
    kato = put(g, db, 0, "Kato the Arm", ("base", 0))
    ally = put(g, db, 0, "Forecaster", ("base", 0))
    other = put(g, db, 0, "Forecaster", ("base", 0))
    g.restruct()
    g.add_mod(kato, "keyword", ("assault", 2), duration="turn")
    g.add_mod(kato, "might", 1, duration="turn")
    km = g.chars(kato).might
    am = g.chars(ally).might
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (kato,) and o[2] == ("bf", 0)))
    seen = []

    def pick(d):
        if d.kind == "choose" and ally in d.options:
            seen.append(list(d.options))
            return ally
        return None
    _drive(g, pick)
    assert seen and sorted(seen[0]) == sorted([ally, other])
    assert g.chars(other).might == am and g.chars(other).kw("assault") == 0
    ch = g.chars(ally)
    assert ch.might == am + km
    assert ch.kw("deflect") == 1 and ch.kw("assault") == 2
    _drive(g, lambda d: ("end_turn",) if ("end_turn",) in d.options and not g.chain else None,
           stop=lambda d: g.turn_player == 1)
    ch = g.chars(ally)
    assert ch.might == am and ch.kw("deflect") == 0 and ch.kw("assault") == 0


def test_daisy_costs_less_per_tribe_tag_and_stuns_when_attacking_with_all_four(db):
    """Daisy!: "Reduce my cost by [1] for each of the following tags among your units — Bird, Cat, Dog, and Poro. When I
    attack while your units have all 4 tags, [Stun] an enemy unit here." Each tag counts once (two Birds are one tag);
    with all four Daisy costs [4] less, and attacking stuns an enemy unit there. With three tags she doesn't."""
    for four in (True, False):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        _clear_own_board(g, 1)
        d_hand = give(g, 0, "Daisy!", db)
        put(g, db, 0, "Soaring Scout", ("base", 0))
        put(g, db, 0, "Soaring Scout", ("base", 0))
        put(g, db, 0, "Pakaa Cub", ("base", 0))
        put(g, db, 0, "Cemetery Attendant", ("base", 0))
        if four:
            put(g, db, 0, "Pouty Poro", ("base", 0))
        g.restruct()
        energy = g.card_cost(0, d_hand, "hand")[0]
        assert energy == _card(db, "Daisy!").energy - (4 if four else 3)
        daisy = put(g, db, 0, "Daisy!", ("base", 0))
        foe = put(g, db, 1, "Pouty Poro", ("bf", 0))
        g.restruct()
        g.add_mod(foe, "might", 20, duration="turn")            # survives the combat
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (daisy,) and o[2] == ("bf", 0)))
        _drive(g, lambda d: foe if d.kind == "choose" and foe in d.options else None)
        assert g.objects[foe].stunned == four


def test_maduli_moves_only_to_an_occupied_enemy_battlefield_she_outmights(db):
    """Maduli the Gatekeeper: "[Chaos]: Move me to an occupied enemy battlefield if my Might is greater than the total
    Might of enemy units there." With a small enemy unit at one enemy battlefield and a big one at the other, only the
    first is offered and she moves there."""
    g = _fresh(db, "kennen_tempest")
    _clear_own_board(g, 0)
    _clear_own_board(g, 1)
    mad = put(g, db, 0, "Maduli the Gatekeeper", ("base", 0))
    small = put(g, db, 1, "Pouty Poro", ("bf", 0))
    big = put(g, db, 1, "Pouty Poro", ("bf", 1))
    for bf in g.battlefields:
        bf.controller = 1
    _set_runes(g, db, 0, [("chaos", False)])
    g.restruct()
    g.add_mod(big, "might", 20, duration="turn")
    assert g.chars(mad).might > g.chars(small).might
    d = g.run()
    act = [o for o in d.options if o[0] == "activate" and o[1] == mad]
    assert act
    g.choose(act[0])
    offered = []

    def pick(d):
        if d.kind == "choose_location" or (d.kind == "choose" and ("bf", 0) in d.options):
            offered.append(list(d.options))
            return ("bf", 0)
        return None
    _drive(g, pick, stop=lambda d: d.kind == "action" and not g.chain and g.combat is None and g.showdown is None)
    assert all(o == [("bf", 0)] for o in offered)
    assert g.objects[mad].location == ("bf", 0)


def test_weaponmaster_pays_the_whole_equip_cost_not_just_its_power(db):
    """[Weaponmaster] (CR 821.1.c): "Pay the cost of its Equip ability, reduced by [A], to attach it." Only one Power is
    waived; the rest of the Equip cost is still paid. Blade of the Ruined King ("[Equip] — [Order], Kill a friendly
    unit") was attached without killing anything, and Shepherd's Heirloom ("[Equip] — Spend 1 XP") with no XP spent."""
    for gear, ready in (("Blade of the Ruined King", True), ("Shepherd's Heirloom", False), ("Shepherd's Heirloom", True)):
        g, u = _spell_setup(db, "sett_the_boss", "Lucian, Merciless")
        eq = put(g, db, 0, gear, ("base", 0))
        ally = put(g, db, 0, "Pouty Poro", ("base", 0))
        g.players[0].xp = 1 if ready else 0
        g.restruct()
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == u and ("base", 0) in o))
        picked = []

        def pick(d):
            if d.kind == "yesno" and any("Equipment" in str(x) for x in (d.labels or ())):
                return True
            if d.kind == "choose" and ally in d.options:
                picked.append(sorted(o for o in d.options if isinstance(o, int)))
                return ally
            return None
        _drive(g, pick=pick)
        if gear == "Blade of the Ruined King":
            assert picked and g.objects[ally].zone == "trash" and g.objects[eq].attached_to == u
        elif ready:
            assert g.players[0].xp == 0 and g.objects[eq].attached_to == u
        else:
            assert g.objects[eq].attached_to is None and g.objects[ally].zone == "board"


def test_glowstone_hands_itself_over_and_burns_its_controllers_units(db):
    """Glowstone: "Disempower this, [T]: Choose a player. They gain control of this and recall it." and "At the end of
    your turn, kill this and deal 5 to all units you control." Only the Empower keyword was scripted. Handed to the
    opponent, it goes to their base; at the end of its controller's turn it dies and deals 5 to their units only."""
    g = _fresh(db, "kennen_tempest")
    _clear_own_board(g, 0)
    _clear_own_board(g, 1)
    gs = put(g, db, 0, "Glowstone", ("base", 0))
    mine = put(g, db, 0, "Pouty Poro", ("base", 0))
    theirs = put(g, db, 1, "Pouty Poro", ("base", 1))
    g.objects[gs].empowered = 1          # Empower can't be used now ("Use only if not Empowered"): one ability left
    g.restruct()
    d = g.run()
    act = [o for o in d.options if o[0] == "activate" and o[1] == gs]
    assert len(act) == 1, act
    g.choose(act[0])
    _drive(g, pick=lambda d: 1 if d.kind == "choose_player" else None)
    o = g.objects[gs]
    assert o.controller == 1 and o.location == ("base", 1) and o.empowered == 0 and o.exhausted
    # end of P0's turn: Glowstone is P1's, nothing happens to anyone
    g.choose(("end_turn",))
    _drive(g, stop=lambda d: g.turn_player == 1)
    assert g.objects[gs].zone == "board" and g.objects[mine].zone == "board"
    # end of P1's turn: it dies and deals 5 to P1's units
    _drive(g, pick=lambda d: ("end_turn",) if d.kind == "action" and d.player == 1 and ("end_turn",) in d.options else None,
           stop=lambda d: g.turn_player == 0)
    assert g.objects[gs].zone == "trash" and g.objects[theirs].zone == "trash" and g.objects[mine].zone == "board"


def test_stealthy_pursuer_may_follow_a_friendly_unit_that_moves_from_its_location(db):
    """Stealthy Pursuer: "When a friendly unit moves from my location, I may be moved with it." It was unscripted. With yes
    it goes to the unit's destination, with no it stays."""
    for answer in (True, False):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        _clear_own_board(g, 1)
        sp = put(g, db, 0, "Stealthy Pursuer", ("base", 0))
        ally = put(g, db, 0, "Pouty Poro", ("base", 0))
        g.objects[sp].exhausted = True          # so the only standard move is the ally's
        g.restruct()
        d = g.run()
        mv = next(o for o in d.options if o[0] == "move" and o[1] == (ally,) and o[2] == ("bf", 0))
        g.choose(mv)
        asked = []

        def pick(d):
            if d.kind == "yesno" and any("Pursuer" in str(x) for x in (d.labels or ())):
                asked.append(1)
                return answer
            return None
        _drive(g, pick=pick)
        assert asked == [1]
        assert g.objects[ally].location == ("bf", 0)
        assert g.objects[sp].location == (("bf", 0) if answer else ("base", 0))


def test_bushwhack_trap_lets_its_controller_hide_an_additional_card_at_its_battlefield(db):
    """Bushwhack Trap: "[Deploy] While you or an ally control this battlefield, that player may hide an additional card
    here." It was keywords-only, so only one card could be hidden there. Its controller may now hide two there; an
    opponent's Trap gives nothing, and it does nothing at another battlefield."""
    hidden = [c.name for c in db if not c.is_token and c.keywords.get("hidden")][:3]
    for trap_owner, trap_bf, allowed in ((0, 0, 2), (1, 0, 1), (0, 1, 1), (None, 0, 1)):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        _clear_own_board(g, 1)
        g.set_bf_controller(0, 0)
        if trap_owner is not None:
            put(g, db, trap_owner, "Bushwhack Trap", ("bf", trap_bf))
        g.restruct()
        done = 0
        for name in hidden:
            if g.do_hide(0, give(g, 0, name, db), ("bf", 0)):
                done += 1
        assert done == allowed, (trap_owner, trap_bf, done)


def test_the_ball_draws_or_deals_2_to_enemy_units_here_when_played(db):
    """The Ball: "[Deploy] [Ganking] When you play or move this, choose one — Draw 1. Deal 2 to enemy units here." It
    was keywords-only, so playing it did nothing. Its controller now picks a mode as the trigger goes on the chain."""
    for mode in (0, 1):
        g, ball = _spell_setup(db, "kennen_tempest", "The Ball")
        _set_runes(g, db, 0, [("calm", False)] * 8)
        g.set_bf_controller(0, 0)
        foe = put(g, db, 1, "Legion Rearguard", ("bf", 0))
        other = put(g, db, 1, "Legion Rearguard", ("bf", 1))
        hand = len(g.players[0].hand)
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == ball and (len(o) < 3 or o[2] == ("bf", 0))))
        seen = []

        def pick(d):
            if d.kind == "mode":
                seen.append(list(d.labels))
                return d.options[mode]
            return None
        _drive(g, pick=pick)
        assert seen == [["Draw 1", "Deal 2 to enemy units here"]]
        assert g.objects[ball].zone == "board" and g.objects[ball].location == ("bf", 0)
        assert len(g.players[0].hand) == hand - 1 + (1 if mode == 0 else 0)
        assert g.objects[foe].damage == (2 if mode == 1 else 0) or g.objects[foe].zone == "trash"
        assert g.objects[other].damage == 0


def test_stalking_wolf_kills_a_bird_cat_dog_or_poro_and_may_go_to_its_battlefield(db):
    """Stalking Wolf: "[Ambush] As an additional cost to play me, kill a Bird, Cat, Dog, or Poro you control. You may
    play me to its battlefield (even if you don't have other units there)." It was keywords-only (the parser read "poro
    you control" as tags), so it cost nothing extra. The kill is a mandatory cost (any such unit of yours); with none it
    can't be played; the battlefield of such a unit is a legal location and the Wolf stays there after the kill."""
    def setup(poros):
        g, wolf = _spell_setup(db, "kennen_tempest", "Stalking Wolf")
        _set_runes(g, db, 0, [("order", False)] * 4 + [("chaos", False)] * 4)
        _clear_own_board(g, 0)
        g.set_bf_controller(0, 0)
        g.set_bf_controller(1, None)
        return g, wolf, [put(g, db, 0, "Pouty Poro", loc) for loc in poros]

    g, wolf, _ = setup([])
    assert not any(o[0] == "play" and o[1] == wolf for o in g.run().options)

    g, wolf, (poro,) = setup([("bf", 1)])
    d = g.run()
    assert {o[2] for o in d.options if o[0] == "play" and o[1] == wolf} >= {("base", 0), ("bf", 0), ("bf", 1)}
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == wolf and o[2] == ("bf", 1)))
    _drive(g)
    assert g.objects[poro].zone == "trash"
    assert g.objects[wolf].zone == "board" and g.objects[wolf].location == ("bf", 1)

    for keep in (0, 1):
        g, wolf, poros = setup([("bf", 1), ("base", 0)])
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "play" and o[1] == wolf and o[2] == ("base", 0)))
        asked = []

        def pick(d):
            if d.kind == "choose" and d.player == 0 and sorted(d.options) == sorted(poros):
                asked.append(1)
                return poros[1 - keep]
            return None
        _drive(g, pick=pick)
        assert asked == [1] and g.objects[wolf].location == ("base", 0)
        assert g.objects[poros[keep]].zone == "board" and g.objects[poros[1 - keep]].zone == "trash"


def test_gravity_field_taxes_opponents_moves_to_its_battlefield(db):
    """Gravity Field: "[Deploy] Opponents must pay [1][A] to move one or more units to this battlefield." The line was
    missing (partial), so moves there were free. An opponent's Standard Move there now also costs [1][A] (once per move,
    however many units), isn't offered without it, and its controller's own moves are free."""
    def setup(field_owner, runes):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        _clear_own_board(g, 1)
        put(g, db, field_owner, "Gravity Field", ("bf", 0))
        units = [put(g, db, 0, "Legion Rearguard", ("base", 0)) for _ in range(2)]
        _set_runes(g, db, 0, [("order", False)] * runes)
        g.restruct()
        return g, units

    def moves(g, dest):
        return [o for o in g.run().options if o[0] == "move" and o[2] == dest]

    g, units = setup(1, 0)
    assert not moves(g, ("bf", 0)) and moves(g, ("bf", 1))
    g, units = setup(1, 3)
    mv = moves(g, ("bf", 0))
    assert len(mv) == 3
    g.choose(next(o for o in mv if len(o[1]) == 2))
    _drive(g, pick=lambda d: d.options[0] if d.kind == "pay" else None, stop=lambda d: d.kind == "action")
    assert all(g.objects[u].location == ("bf", 0) for u in units)
    assert len(g.players[0].runes) == 2            # the [A] recycled a rune
    g, units = setup(0, 0)
    assert len(moves(g, ("bf", 0))) == 3


def test_skyfall_of_areion_makes_hold_effects_conquer_effects_and_vice_versa(db):
    """Skyfall of Areion (keywords only): "My hold effects are also conquer effects, and vice versa" (CR 383.4.c-d).
    Kai'Sa, Survivor ("When I conquer, draw 1") equipped with it draws when her controller holds there too, a conquer
    still draws once, and a [Hunt] unit's "When I conquer or hold" still triggers once per event."""
    def run(equip, how, name="Kai'Sa, Survivor"):
        g = _fresh(db)
        u = put(g, db, 0, name, ("bf", 0))
        g.objects[u].defn = _card(db, name)
        if equip:
            gear = put(g, db, 0, "Skyfall of Areion", ("bf", 0))
            g.do_attach(gear, u)
        g.restruct()
        g.pending = None
        h, xp = len(g.players[0].hand), g.players[0].xp
        g._score(0, 0, how)
        g.dirty = True
        _drive(g, pick=lambda d: False if d.kind == "yesno" else None,      # not the legend's "exhaust me to draw 1"
               stop=lambda d: d.kind == "action" and not g.chain)
        return len(g.players[0].hand) - h, g.players[0].xp - xp

    assert run(False, "hold")[0] == 0
    assert run(True, "hold")[0] == 1
    assert run(False, "conquer")[0] == 1 and run(True, "conquer")[0] == 1
    hunt = run(False, "hold", "Wuju Apprentice")[1]
    assert hunt > 0 and run(True, "hold", "Wuju Apprentice")[1] == hunt


def test_the_zero_drive_banishes_its_unit_and_plays_it_back_for_free(db):
    """The Zero Drive (partial): "[Deathknell] — Banish me" (effect) and "[3][Mind], Banish this: Play all units banished
    with this, ignoring their costs. (Use only if unattached.)" The ability was missing. It isn't offered while attached;
    once the equipped unit dies and is banished (the gear is recalled, unattached), paying banishes the gear and plays
    that unit for free; a unit banished another way is not played."""
    from riftsim.core.vm import Context
    g = _fresh(db, "kennen_tempest")
    _clear_own_board(g, 0)
    u = put(g, db, 0, "Forecaster", ("bf", 0))
    gear = put(g, db, 0, "The Zero Drive", ("bf", 0))
    g.do_attach(gear, u)
    other = give(g, 0, "Forecaster", db)
    g._to_zone(g.objects[other], "banish")
    _set_runes(g, db, 0, [("mind", False)] * 4)
    g.restruct()
    g.pending = None
    assert not any(o[0] == "activate" and o[1] == gear for o in g.run().options)
    g.pending = None
    g.do_kill([u], Context(1, None))
    g.dirty = True
    _drive(g, stop=lambda d: d.player == 0 and d.kind == "action" and not g.chain)
    assert g.objects[u].zone == "banish" and g.objects[gear].attached_to is None
    act = [o for o in g.run().options if o[0] == "activate" and o[1] == gear]
    assert act
    g.choose(act[0])
    _drive(g, pick=lambda d: ("base", 0) if d.kind == "choose_location" and ("base", 0) in d.options else None,
           stop=lambda d: d.player == 0 and d.kind == "action" and not g.chain)
    assert g.objects[gear].zone == "banish"
    assert g.objects[u].zone == "board" and g.objects[other].zone == "banish"
    # [3][Mind] paid (3 runes exhausted, one of them recycled for the Mind), the unit free
    assert len(g.players[0].runes) == 3 and sum(1 for r in g.players[0].runes if not g.objects[r].exhausted) == 1


def test_keeper_of_masks_plays_two_reflections_that_become_copies_of_it(db):
    """Keeper of Masks (keywords only; errata: "When you play me, play two Reflection unit tokens here. Then do this: They
    become copies of me."): the two Reflections come where Keeper was played, and a separate reflexive item (players get
    priority before it, CR 388) makes them copies of Keeper ([Temporary] included); the copies don't trigger again."""
    g = _fresh(db, "kennen_tempest")
    _clear_own_board(g, 0)
    k = give(g, 0, "Keeper of Masks", db)
    _set_runes(g, db, 0, [("mind", False)] * 3)
    g.restruct()
    g.pending = None
    assert ("play", k, ("base", 0)) in g.run().options
    g.choose(("play", k, ("base", 0)))
    labels = []

    def pick(d):
        if g.chain:
            labels.append(g.chain[-1].label)
        return None
    _drive(g, pick=pick, stop=lambda d: d.player == 0 and d.kind == "action" and not g.chain)
    refl = [u for u, o in g.objects.items() if o.zone == "board" and o.defn.name == "Reflection"]
    assert len(refl) == 2 and all(g.objects[u].location == ("base", 0) for u in refl)
    assert all(g.objects[u].base_defn().name == "Keeper of Masks" for u in refl)
    assert all(g.has_keyword(u, "temporary") for u in refl)
    assert any("become copies" in (l or "") for l in labels)
    assert sum(1 for o in g.objects.values() if o.zone == "board" and o.defn.name == "Reflection") == 2


def test_ava_achiever_pays_mind_to_play_a_hidden_card_from_hand_at_her_battlefield(db):
    """Ava Achiever (errata): "When I attack, you may pay [C] to play a card with [Hidden] from your hand, ignoring its
    cost. If it's a unit, play it here." With one Mind rune she pays it as the trigger is finalized; only the cards with
    [Hidden] (Pakaa Cub, Zhonya's Hourglass, not Pouty Poro) are offered, and the Cub comes to her battlefield for free.
    Without Mind Power the "you may" isn't offered and the Cub stays in hand."""
    for mind in (True, False):
        g = _fresh(db, "kennen_tempest")
        _clear_own_board(g, 0)
        _clear_own_board(g, 1)
        ps = g.players[0]
        for h in list(ps.hand):
            g._to_zone(g.objects[h], "trash")
        cub = give(g, 0, "Pakaa Cub", db)
        zh = give(g, 0, "Zhonya's Hourglass", db)
        poro = give(g, 0, "Pouty Poro", db)
        ava = put(g, db, 0, "Ava Achiever", ("base", 0))
        foe = put(g, db, 1, "Pouty Poro", ("bf", 0))
        _set_runes(g, db, 0, [("mind" if mind else "fury", False)])
        g.restruct()
        g.add_mod(ava, "might", 20, duration="turn")
        d = g.run()
        g.choose(next(o for o in d.options if o[0] == "move" and o[1] == (ava,) and o[2] == ("bf", 0)))
        asked, offered = [], []

        def pick(d):
            if d.kind == "yesno" and g.chain and g.chain[-1].uid == ava:
                asked.append(True)
                return True
            if d.kind in ("choose", "pick") and cub in d.options:
                offered.append(set(d.options))
                return cub
            if d.kind == "yesno":
                return False
            return None
        _drive(g, pick, stop=lambda d: d.kind == "action" and not g.chain and g.combat is None and g.showdown is None)
        if mind:
            assert asked and offered == [{cub, zh}]
            assert g.objects[cub].zone == "board" and g.objects[cub].location == ("bf", 0)
            assert g.objects[zh].zone == "hand" and g.objects[poro].zone == "hand"
            assert not ps.runes                 # the Mind rune was recycled for the [C]
        else:
            assert not asked and not offered
            assert g.objects[cub].zone == "hand"


def test_relentless_pursuit_moves_attaches_and_lets_the_unit_go_home_after_conquering(db):
    """Relentless Pursuit (errata): "Move a friendly unit. You may attach up to one Equipment with the same controller to
    it. This turn, that unit has "When I conquer, you may move me to my base."" The unit, the destination and up to one
    Equipment of its controller (not the opponent's) are chosen as it is played; the unit moves, the Long Sword is
    attached, it conquers the empty battlefield and the granted trigger moves it back to base."""
    g, sp = _spell_setup(db, "kaisa_void", "Relentless Pursuit")
    _clear_own_board(g, 0)
    _clear_own_board(g, 1)
    me = put(g, db, 0, "Legion Rearguard", ("base", 0))
    sword = put(g, db, 0, "Long Sword", ("base", 0))
    theirs = put(g, db, 1, "Long Sword", ("base", 1))
    for x in (sword, theirs):
        g.objects[x].defn = _card(db, "Long Sword")
    g.restruct()
    seen, asked = {}, []

    def pick(d):
        if d.kind == "choose" and me in d.options:
            return me
        if d.kind in ("choose_location", "choose") and ("bf", 0) in d.options:
            return ("bf", 0)
        if d.kind == "choose_many" and (sword,) in d.options:
            seen["eq"] = {x for o in d.options for x in o}
            return (sword,)
        if d.kind == "yesno" and g.chain and g.chain[-1].uid == me:
            asked.append(True)
            return True
        if d.kind == "yesno":
            return False
        return None
    pts = g.players[0].points
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == sp))
    _drive(g, pick, stop=lambda d: d.kind == "action" and not g.chain and g.combat is None and g.showdown is None
           and g.objects[sp].zone != "chain")
    assert theirs not in seen["eq"]
    assert g.objects[sword].attached_to == me
    assert g.players[0].points == pts + 1               # it conquered
    assert asked and g.objects[me].location == ("base", 0)
    assert g.objects[sword].location == ("base", 0)       # the Equipment moved with it (CR 719.3.a)
