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
