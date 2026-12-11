"""Cards scripted for the 2026-11-27 post-ban deck refresh: Forge of the Fluft (Azir), Kharox (Vex)."""
import pathlib

import pytest

from riftsim.core.cards import CardDB
from riftsim.core.deck import Deck
from riftsim.core.scripts import script_all
from test_champions import put
from test_targeting import main_phase

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def db():
    return script_all(CardDB.load(str(ROOT / "data/cards/riftbound.json")))


@pytest.fixture(scope="module")
def decks(db):
    return [Deck.load(str(ROOT / "data/decks/tournament/azir_emperor.json"), db),
            Deck.load(str(ROOT / "data/decks/tournament/vex_gloomist.json"), db)]


def _settle(g, pick=None, limit=60):
    for _ in range(limit):
        d = g.run()
        if d is None:
            return None
        if pick is not None:
            c = pick(d)
            if c is not None:
                g.choose(c)
                continue
        if d.kind == "action" and not g.chain and g.showdown is None and g.combat is None:
            return d
        g.choose(("pass",) if ("pass",) in d.options else d.options[0])
    raise AssertionError("did not settle")


def _forge_bf(g):
    return next(i for i, bf in enumerate(g.battlefields) if g.objects[bf.uid].defn.name == "Forge of the Fluft")


def test_scripted(db):
    for n in ("Forge of the Fluft", "Kharox"):
        assert db.card(n).script_status == "manual"


def test_forge_gives_legend_attach_only_while_controlled(db, decks):
    g = main_phase(db, decks)
    if not any(g.objects[bf.uid].defn.name == "Forge of the Fluft" for bf in g.battlefields):
        g.objects[g.battlefields[0].uid].defn = db.card("Forge of the Fluft")
        g.restruct()
    i = _forge_bf(g)
    legend = g.players[0].legend
    label = "[T]: Attach an Equipment you control to a unit you control."
    has = lambda: any(getattr(ab, "label", "") == label for ab in g.abilities(legend))
    g.set_bf_controller(i, None)
    assert not has()
    g.set_bf_controller(i, 0)
    assert has()
    unit = put(g, db, 0, "Vi, Peacekeeper", ("base", 0))
    sword = put(g, db, 0, "B.F. Sword", ("base", 0), exclude=(unit,))
    g.objects[legend].exhausted = False
    g.bump()
    d = g.run()
    act = next(o for o in d.options if o[0] == "activate" and o[1] == legend)
    g.choose(act)
    _settle(g, pick=lambda d: sword if sword in d.options else (unit if unit in d.options else None))
    assert g.objects[sword].attached_to == unit
    assert g.objects[legend].exhausted


def test_kharox_empower_burns_3_and_plays_their_unit(db, decks):
    g = main_phase(db, decks)
    kx = put(g, db, 0, "Kharox", ("base", 0))
    opp = g.players[1]
    victim = next(u for u in opp.deck if g.objects[u].base_defn().is_unit)
    g._to_zone(g.objects[victim], "trash")
    deck_before = len(opp.deck)
    g.bump()
    g.do_empower(kx)
    _settle(g, pick=lambda d: (victim if victim in d.options else
                               (True if d.kind in ("yesno", "may") and True in d.options else None)))
    assert len(opp.deck) <= deck_before - 3 + 0 or g.players[1].burned_out
    o = g.objects[victim]
    assert o.zone == "board" and o.controller == 0


def test_banned_cards_helper(db):
    riven = Deck.load(str(ROOT / "data/decks/preban/riven_exile.json"), db)
    assert "Riven, Broken Blade" in riven.banned_cards(db)
    assert riven.banned_cards(db, on_date="2026-11-22") == []
    azir = Deck.load(str(ROOT / "data/decks/tournament/azir_emperor.json"), db)
    assert azir.banned_cards(db, on_date="2026-11-23") == []


def test_matriarch_empower_plays_small_unit_from_trash_to_base(db, decks):
    g = main_phase(db, decks)
    tm = put(g, db, 0, "Tail-Cloaked Matriarch", ("base", 0))
    small = next(u for u in g.players[0].deck if u != tm and g.objects[u].zone == "deck")
    g.objects[small].defn = db.card("Pit Rookie")
    g._to_zone(g.objects[small], "trash")
    big = next(u for u in g.players[0].deck if u not in (tm, small) and g.objects[u].zone == "deck")
    g.objects[big].defn = db.card("Kharox")
    g._to_zone(g.objects[big], "trash")
    g.restruct()
    g.do_empower(tm)
    seen = []

    def pick(d):
        seen.append(list(d.options))
        if small in d.options:
            return small
        return True if True in d.options and d.kind != "action" else None
    _settle(g, pick=pick)
    assert not any(big in opts for opts in seen)          # Energy cost 6: not offered
    o = g.objects[small]
    assert o.zone == "board" and o.location == ("base", 0)


def test_arachnoid_horror_lone_enemy_battlefield(db, decks):
    g = main_phase(db, decks)
    i = 0
    loc = ("bf", i)
    for u in list(g.units_at(loc)):
        g._to_zone(g.objects[u], "trash")
    g.set_bf_controller(i, 1)
    enemy = put(g, db, 1, "Pit Rookie", loc)
    ah = next(u for u in g.players[0].deck if g.objects[u].zone == "deck")
    g.objects[ah].defn = db.card("Arachnoid Horror")
    g._to_zone(g.objects[ah], "hand")
    other = next(u for u in g.players[0].deck if g.objects[u].zone == "deck")
    g.objects[other].defn = db.card("Pit Rookie")
    g._to_zone(g.objects[other], "hand")
    g.restruct()
    assert loc in g._play_locations(0, ah, "hand")
    assert loc not in g._play_locations(0, other, "hand")
    put(g, db, 0, "Arachnoid Horror", ("base", 0))       # on the board: friendly units may go there too
    assert loc in g._play_locations(0, other, "hand")
    put(g, db, 1, "Pit Rookie", loc, exclude=(enemy,))    # two enemies: no longer alone
    assert loc not in g._play_locations(0, ah, "hand")


def test_active_tournament_decks_are_legal_scripted_and_ban_free(db):
    import glob
    paths = sorted(glob.glob(str(ROOT / "data/decks/tournament/*.json")))
    assert len(paths) >= 10
    for p in paths:
        d = Deck.load(p, db)
        assert d.validate(db) == [], p
        assert d.banned_cards(db) == [], (p, d.banned_cards(db))


def _deck_top(g, p, names):
    """Make the top cards of p's Main Deck the given cards (deck[0] is the top)."""
    out = []
    for i, n in enumerate(names):
        u = g.players[p].deck[i]
        g.objects[u].defn = db_ref[0].card(n)
        out.append(u)
    g.restruct()
    return out


db_ref = []


def test_rift_herald_move_reveals_a_unit_and_draws_it(db, decks):
    db_ref[:] = [db]
    g = main_phase(db, decks)
    assert db.card("Rift Herald").script_status == "manual"
    rh = put(g, db, 0, "Rift Herald", ("base", 0))
    top = _deck_top(g, 0, ["Pit Rookie", "Salvage", "Kharox"])
    hand0, deck0 = len(g.players[0].hand), len(g.players[0].deck)
    g.do_move([rh], ("bf", 0))
    seen = []

    def pick(d):
        if d.kind != "action" and (top[0],) in d.options:
            seen.append(list(d.options))
            return (top[0],)
        return None
    _settle(g, pick=pick)
    assert seen and (top[1],) not in seen[0] and (top[2],) in seen[0]   # only units can be revealed
    assert g.objects[top[0]].zone == "hand"
    assert len(g.players[0].hand) == hand0 + 1
    assert len(g.players[0].deck) == deck0 - 1           # the other two are recycled to the bottom
    assert g.players[0].deck[-2:] and set(g.players[0].deck[-2:]) == {top[1], top[2]}


def test_rift_herald_deathknell_plays_unit_from_hand_ignoring_energy(db, decks):
    g = main_phase(db, decks)
    rh = put(g, db, 0, "Rift Herald", ("base", 0))
    big = next(u for u in g.players[0].deck if g.objects[u].zone == "deck")
    g.objects[big].defn = db.card("Rift Herald")           # Energy 8, Power [A]
    g._to_zone(g.objects[big], "hand")
    g.restruct()
    for r in g.players[0].runes:
        g.objects[r].exhausted = False
    g.bump()
    g.do_kill([rh])
    _settle(g, pick=lambda d: big if big in d.options else None)
    o = g.objects[big]
    assert o.zone == "board" and o.location == ("base", 0)


def _smoke_setup(db, decks, temporary=True):
    g = main_phase(db, decks)
    loc = ("bf", 0)
    for u in list(g.units_at(loc)):
        g._to_zone(g.objects[u], "trash")
    g.set_bf_controller(0, 0)
    if temporary:
        a = g.play_token(0, "Sprite", loc, ready=True)
        a = a[0] if isinstance(a, (list, tuple)) else a
    else:
        a = put(g, db, 0, "Pit Rookie", loc)
    b = put(g, db, 0, "Pit Rookie", ("base", 0), exclude=(a,))
    sm = next(u for u in g.players[0].deck if g.objects[u].zone == "deck" and u not in (a, b))
    g.objects[sm].defn = db.card("Smoke and Mirrors")
    g._to_zone(g.objects[sm], "hand")
    for r in g.players[0].runes:
        g.objects[r].exhausted = False
    g.restruct()
    g.bump()
    return g, a, b, sm


def _play_smoke(g, a, b, sm):
    d = g.run()
    act = next(o for o in d.options if o[0] == "play" and o[1] == sm)
    g.choose(act)
    _settle(g, pick=lambda d: a if a in d.options else (b if b in d.options else
                                                       (d.options[0] if d.kind == "pay" else None)))


def test_smoke_and_mirrors_swaps_when_one_is_temporary_and_draws(db, decks):
    assert db.card("Smoke and Mirrors").script_status == "manual"
    g, a, b, sm = _smoke_setup(db, decks)
    hand = len(g.players[0].hand)
    _play_smoke(g, a, b, sm)
    assert g.objects[a].location == ("base", 0) and g.objects[b].location == ("bf", 0)
    assert len(g.players[0].hand) == hand - 1 + 1


def test_smoke_and_mirrors_without_temporary_only_draws(db, decks):
    g, a, b, sm = _smoke_setup(db, decks, temporary=False)
    hand = len(g.players[0].hand)
    _play_smoke(g, a, b, sm)
    assert g.objects[a].location == ("bf", 0) and g.objects[b].location == ("base", 0)
    assert len(g.players[0].hand) == hand


def _clear_bf(g, i, controller=0):
    loc = ("bf", i)
    for u in list(g.units_at(loc)):
        g._to_zone(g.objects[u], "trash")
    g.set_bf_controller(i, controller)
    return loc


def test_shepherds_heirloom_fully_scripted(db):
    c = db.card("Shepherd's Heirloom")
    assert c.script_status == "auto"
    eq = next(a for a in c.abilities if getattr(a, "is_equip", False))
    assert eq.cost.get("xp") == 1


def test_risen_altar_empower_costs_1_or_any_less_here(db, decks):
    assert db.card("Risen Altar").script_status == "manual"
    g = main_phase(db, decks)
    loc = _clear_bf(g, 0)
    g.objects[g.battlefields[0].uid].defn = db.card("Risen Altar")
    g.restruct()
    sa = put(g, db, 0, "Serene Ascetic", loc)
    ab = next(a for a in g.abilities(sa) if a.is_empower)
    assert sorted(e for e, _ in g.ability_cost_variants(ab, sa, 3, [])) == [2]
    other = put(g, db, 0, "Serene Ascetic", ("base", 0), exclude=(sa,))
    assert g.ability_cost_variants(ab, other, 3, []) == [(3, [])]          # only units here
    assert len(g.ability_cost_variants(ab, sa, 1, ["calm"])) == 2         # [1] less or [A] less: the payer's pick
    g.set_bf_controller(0, 1)
    assert g.ability_cost_variants(ab, sa, 3, []) == [(3, [])]             # "your units": the altar's controller
    # activation with exactly 2 Energy available pays the reduced cost
    g.set_bf_controller(0, 0)
    runes = g.players[0].runes
    for r in runes:
        g.objects[r].exhausted = True
    for r in runes[:2]:
        g.objects[r].exhausted = False
    g.bump()
    d = g.run()
    act = next(o for o in d.options if o[0] == "activate" and o[1] == sa)
    g.choose(act)
    _settle(g)
    assert g.objects[sa].empowered


def test_shady_spectacles_copies_while_attached(db, decks):
    assert db.card("Shady Spectacles").script_status == "manual"
    g = main_phase(db, decks)
    unit = put(g, db, 0, "Pit Rookie", ("base", 0))
    model = put(g, db, 0, "Serene Ascetic", ("base", 0), exclude=(unit,))
    sp = put(g, db, 0, "Shady Spectacles", ("base", 0), exclude=(unit, model))
    g.bump()
    d = g.run()
    act = next(o for o in d.options if o[0] == "activate" and o[1] == sp)
    g.choose(act)
    seen = []

    def pick(d):
        if d.kind == "choose" and model in d.options and d.info.get("source") == sp:
            seen.append(list(d.options))
            return model
        return unit if unit in d.options and d.kind != "action" else None
    _settle(g, pick=pick)
    assert g.objects[sp].attached_to == unit
    assert seen and unit not in seen[0]                                   # "another friendly unit"
    assert g.chars(unit).name == "Serene Ascetic" and g.chars(unit).might == db.card("Serene Ascetic").might
    g.do_detach(sp)
    assert g.chars(unit).name == "Pit Rookie"


# ---------------------------------------------------------------- 2026-12-10: Qingdao Regional Open refresh
@pytest.fixture(scope="module")
def qd_decks(db):
    return [Deck.load(str(ROOT / "data/decks/tournament/kennen_tempest.json"), db),
            Deck.load(str(ROOT / "data/decks/tournament/diana_scorn.json"), db)]


def _to_hand(g, db, p, name, exclude=()):
    u = next(u for u in g.players[p].deck if u not in exclude and g.objects[u].zone == "deck")
    g.objects[u].defn = db.card(name)
    g._to_zone(g.objects[u], "hand")
    g.restruct()
    return u


def _gust_vs_rebuttal(db, qd_decks, card="Rebuttal"):
    g = main_phase(db, qd_decks)
    loc = _clear_bf(g, 0, controller=None)
    mine = put(g, db, 0, "Pit Rookie", loc)
    theirs = put(g, db, 1, "Pit Rookie", loc, exclude=(mine,))
    gust = _to_hand(g, db, 0, "Gust", exclude=(mine, theirs))
    reb = _to_hand(g, db, 1, card, exclude=(mine, theirs))
    g.do_channel(1, 8)
    for r in g.players[1].runes:
        g.objects[r].exhausted = False
    g.restruct()
    g.bump()
    return g, mine, theirs, gust, reb


def _run_rebuttal(g, gust, reb, theirs, pay=True, new_choice=None):
    d = g.run()
    g.choose(next(o for o in d.options if o[0] == "play" and o[1] == gust))
    asked = {"new": 0, "first": True}

    def pick(d):
        if d.kind == "action" and ("play", reb) in d.options:
            return ("play", reb)
        if d.kind == "choose" and theirs in d.options and asked["first"]:
            asked["first"] = False
            return theirs                                        # Gust's first target: the enemy unit
        if d.kind == "choose" and gust in d.options:
            return gust
        if d.kind == "yesno" and "gain control" in d.labels[0]:
            return pay
        if d.kind == "yesno" and "new choices" in d.labels[0]:
            asked["new"] += 1
            return new_choice is not None
        if d.kind == "choose" and new_choice in d.options:
            return new_choice
        if d.kind == "pay":
            return d.options[0]
        return None
    _settle(g, pick=pick)
    return asked


def test_rebuttal_pay_takes_control_and_retargets(db, qd_decks):
    assert db.card("Rebuttal").script_status == "manual"
    g, mine, theirs, gust, reb = _gust_vs_rebuttal(db, qd_decks)
    asked = _run_rebuttal(g, gust, reb, theirs, pay=True, new_choice=mine)
    assert asked["new"] == 1
    assert g.objects[mine].zone == "hand" and g.objects[mine].owner == 0      # P1's Gust now returned P0's unit
    assert g.objects[theirs].zone == "board"
    assert g.objects[gust].zone == "trash" and gust in g.players[0].trash    # the card goes to its owner's trash


def test_rebuttal_keep_choices_after_control(db, qd_decks):
    g, mine, theirs, gust, reb = _gust_vs_rebuttal(db, qd_decks)
    _run_rebuttal(g, gust, reb, theirs, pay=True, new_choice=None)
    assert g.objects[theirs].zone == "hand" and g.objects[mine].zone == "board"


def test_rebuttal_decline_counters(db, qd_decks):
    g, mine, theirs, gust, reb = _gust_vs_rebuttal(db, qd_decks)
    _run_rebuttal(g, gust, reb, theirs, pay=False)
    assert g.objects[theirs].zone == "board" and g.objects[mine].zone == "board"
    assert gust in g.players[0].trash


def test_rebuttal_only_spells_costing_4_or_less(db, qd_decks):
    from riftsim.core.vm import Context
    g, mine, theirs, gust, reb = _gust_vs_rebuttal(db, qd_decks)
    sel = db.card("Rebuttal").abilities[0]
    big = _to_hand(g, db, 0, "Falling Comet", exclude=(mine, theirs, gust, reb))
    from riftsim.core.scripts.cards_manual import _chain_spell_sel
    from riftsim.core.objects import ChainItem
    for u in (gust, big):
        g._to_zone(g.objects[u], "chain")
        it = ChainItem(g.next_item_id, "spell", 0, u, None, Context(0, u))
        g.next_item_id += 1
        it.finalized = True
        g.chain.append(it)
    c = Context(1, reb)
    assert _chain_spell_sel(4).matches(g, c, gust) and not _chain_spell_sel(4).matches(g, c, big)
    assert sel is not None


def test_mystic_reversal_new_choices_ignore_deflect_cost(db, qd_decks):
    assert db.card("Mystic Reversal").script_status == "manual"
    g, mine, theirs, gust, reb = _gust_vs_rebuttal(db, qd_decks, card="Mystic Reversal")
    # exactly [4][Calm][Calm][Calm]: three Calm runes and 1 Energy in the pool, so nothing is left for a Deflect tax
    for r in list(g.players[1].runes[3:]):
        g._to_zone(g.objects[r], "rune_deck")
    for r in g.players[1].runes:
        g.objects[r].defn = db.card("Calm Rune")
        g.objects[r].domain = "calm"
    assert len(g.players[1].runes) == 3
    g.add_resources(1, 1, [])
    g.objects[mine].defn = db.card("Pouty Poro")             # [Deflect], 2 [M]: Gust can return it
    g.restruct()
    asked = _run_rebuttal(g, gust, reb, theirs, new_choice=mine)
    assert asked["new"] == 1
    assert g.objects[mine].zone == "hand"                     # chosen though its Deflect tax couldn't be paid (CR 755)


def _tomb_setup(db, qd_decks, friendly_there=True):
    g = main_phase(db, qd_decks)
    loc = _clear_bf(g, 0, controller=0)
    g.objects[g.battlefields[0].uid].defn = db.card("Sandswept Tomb")
    g.restruct()
    u = put(g, db, 0, "Pit Rookie", loc if friendly_there else ("base", 0))
    rtw = _to_hand(g, db, 0, "Ride the Wind", exclude=(u,))
    for r in g.players[0].runes:             # no Chaos anywhere (exhausted runes can still be recycled for Power)
        g.objects[r].defn = db.card("Order Rune")
        g.objects[r].domain = "order"
    ready = g.players[0].runes[:2]
    for r in g.players[0].runes:
        g.objects[r].exhausted = r not in ready
    assert len(ready) == 2
    g.restruct()
    g.bump()
    return g, u, rtw


def test_sandswept_tomb_friendly_target_costs_any_less(db, qd_decks):
    assert db.card("Sandswept Tomb").script_status == "manual"
    g, u, rtw = _tomb_setup(db, qd_decks)
    d = g.run()
    act = ("play", rtw)
    assert act in d.options              # [2][Chaos] with two Order runes: only affordable with the Tomb's [A] less
    g.choose(act)
    _settle(g, pick=lambda d: u if u in d.options and d.kind == "choose" else
            (("base", 0) if ("base", 0) in d.options else (d.options[0] if d.kind == "pay" else None)))
    assert g.objects[rtw].zone == "trash"
    assert g.objects[u].location == ("base", 0)


def test_sandswept_tomb_needs_a_friendly_unit_there(db, qd_decks):
    g, u, rtw = _tomb_setup(db, qd_decks, friendly_there=False)
    d = g.run()
    assert ("play", rtw) not in d.options
    assert g.any_less_variants(2, ["chaos", "mind"], 1) == [(2, ["chaos"]), (2, ["mind"])]
    assert g.any_less_variants(2, [], 1) == [(2, [])]


def test_effect_play_needs_a_target(db, qd_decks):
    # Fizz, Trickster can't replay Siren's Song with no enemy unit that moved this turn (CR 355.6); the shard crash
    from riftsim.core.vm import Context
    g = main_phase(db, qd_decks)
    ss = _to_hand(g, db, 0, "Siren's Song")
    g._to_zone(g.objects[ss], "trash")
    g.restruct()
    assert not g.can_limited_play(0, ss, Context(0, None), ignore="energy")
    assert not g.limited_play(0, ss, Context(0, None), ignore="energy")
    assert g.objects[ss].zone == "trash"
