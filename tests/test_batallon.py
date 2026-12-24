import json
import math
import random
import unittest

from games.batallon import (AMMO, CELL, FUEL, GH, GW, MAP_KINDS, SETTLE_MIN, SUDDEN_TURNS,
                            TICK, WATER, Logic, Mine, Shot, Terrain, make_terrain, surfaces)

OPTS = {"map": "montañas", "time": 30, "hp": 100, "wind": 0}


def logic(seed=3, **kw):
    return Logic({**OPTS, **kw}, seed, 0)


def flat(lg, top=600):
    """Reemplaza el terreno por un piso plano en y=top, y apoya a todos los tanques."""
    t = Terrain()
    for cx in range(GW):
        t.fill_column(cx, top // CELL)
    lg.terrain = t
    for i, tk in enumerate(lg.tanks):
        tk.x, tk.y, tk.air = 200.0 + 300 * i, top - 0.5, False
    return t


def run(lg, seconds, keys=None):
    for _ in range(int(seconds / TICK)):
        if keys is not None:
            lg.held[lg.turn_team] = list(keys)
        lg.step()


class TerrainTest(unittest.TestCase):
    def test_same_seed_same_map(self):
        for kind in MAP_KINDS:
            self.assertEqual(make_terrain(kind, 9).digest(), make_terrain(kind, 9).digest(), kind)
        self.assertNotEqual(make_terrain("islas", 9).digest(), make_terrain("islas", 10).digest())

    def test_every_map_has_ground_and_air(self):
        for kind in MAP_KINDS:
            for seed in range(4):
                g = make_terrain(kind, seed).g
                frac = sum(g) / len(g)
                self.assertTrue(0.12 < frac < 0.75, (kind, seed, frac))

    def test_carve_is_deterministic_and_changes_digest(self):
        a, b = make_terrain("cavernas", 4), make_terrain("cavernas", 4)
        before = a.digest()
        a.carve(1000, 700, 30)
        b.carve(1000, 700, 30)
        self.assertEqual(a.digest(), b.digest())
        self.assertNotEqual(a.digest(), before)
        self.assertFalse(a.solid(1000, 700))

    def test_surfaces_have_headroom(self):
        t = Terrain()
        for cx in range(GW):
            t.fill_column(cx, 150)
        self.assertEqual(surfaces(t, 10), [150])


class SpawnTest(unittest.TestCase):
    def test_four_tanks_per_team_standing_above_water(self):
        for kind in MAP_KINDS:
            for seed in range(5):
                lg = Logic({**OPTS, "map": kind}, seed, 0)
                self.assertEqual([sum(t.team == k for t in lg.tanks) for k in (0, 1)], [4, 4])
                for tk in lg.tanks:
                    self.assertEqual(tk.hp, 100)
                    self.assertLess(tk.y, WATER - 20, (kind, seed))
                    self.assertTrue(lg.body_free(tk.x, tk.y), (kind, seed, tk.x, tk.y))
                    self.assertTrue(lg.supported(tk.x, tk.y), (kind, seed, tk.x, tk.y))

    def test_random_map_and_hp_option(self):
        lg = Logic({**OPTS, "map": "azar", "hp": 150}, 12, 1)
        self.assertIn(lg.map_kind, MAP_KINDS)
        self.assertEqual(lg.turn_team, 1)
        self.assertTrue(all(t.hp == 150 for t in lg.tanks))


class MovementTest(unittest.TestCase):
    def test_driving_uses_fuel_and_stops(self):
        lg = logic()
        flat(lg)
        tk = lg.tanks[lg.active]
        x0 = tk.x
        run(lg, 1.0, [0, 1, 0, 0, 0])
        self.assertGreater(tk.x, x0 + 30)
        self.assertLess(lg.fuel, FUEL)
        run(lg, 8.0, [0, 1, 0, 0, 0])
        self.assertEqual(lg.fuel, 0)
        self.assertAlmostEqual(tk.x, x0 + FUEL, delta=1)

    def test_climbs_small_steps_not_walls(self):
        lg = logic()
        t = flat(lg)
        tk = lg.tanks[lg.active]
        tk.x = 1000.0
        for cx in range(1016 // CELL, 1100 // CELL):       # escalón de 4: lo sube
            t.fill_column(cx, 596 // CELL)
        for cx in range(1060 // CELL, 1100 // CELL):       # pared de 60: no
            t.fill_column(cx, 536 // CELL)
        run(lg, 3.0, [0, 1, 0, 0, 0])
        self.assertLess(tk.y, 596)
        self.assertLess(tk.x, 1060 - 5)
        self.assertGreater(tk.x, 1030)

    def test_falls_off_a_ledge_and_takes_damage_from_height(self):
        lg = logic()
        t = flat(lg, top=900)
        tk = lg.tanks[lg.active]
        for cx in range(0, 1000 // CELL):
            t.fill_column(cx, 500 // CELL)                  # meseta alta hasta x=1000
        tk.x, tk.y = 990.0, 499.5
        run(lg, 0.5, [0, 1, 0, 0, 0])
        self.assertTrue(tk.air or tk.y > 520)
        run(lg, 3.0, [0, 0, 0, 0, 0])
        self.assertFalse(tk.air)
        self.assertAlmostEqual(tk.y, 899.5, delta=1.5)
        self.assertLess(tk.hp, 100)

    def test_water_destroys(self):
        lg = logic()
        flat(lg)
        tk = lg.tanks[lg.active]
        tk.x, tk.y, tk.air = 1500.0, 50.0, True
        lg.terrain.carve(1500, 600, 120)
        lg.terrain.carve(1500, 800, 120)
        for cx in range(1380 // CELL, 1620 // CELL):
            lg.terrain.clear_column(cx, 0, GH)
        run(lg, 4.0)
        self.assertFalse(tk.alive)
        self.assertIn(["kill", lg.tanks.index(tk), "agua"], lg.events)

    def test_only_the_team_in_turn_drives(self):
        lg = logic()
        flat(lg)
        other = lg.tanks[lg.team_idx[1][0]]
        x0 = other.x
        lg.held[1] = [0, 1, 0, 0, 0]
        run(lg, 1.0)
        self.assertEqual(other.x, x0)


class WeaponTest(unittest.TestCase):
    def test_charge_and_fire_makes_a_crater_and_ends_turn(self):
        lg = logic()
        flat(lg)
        tk = lg.tanks[lg.active]
        tk.angle = 45
        run(lg, 0.6, [0, 0, 0, 0, 1])
        self.assertGreater(lg.power, 0.3)
        lg.held[0] = [0, 0, 0, 0, 0]
        lg.step()
        self.assertEqual(lg.phase, "fly")
        self.assertEqual(len(lg.shots), 1)
        team = lg.turn_team
        run(lg, 12)
        self.assertTrue(any(e[0] == "x" for e in lg.events))
        self.assertNotEqual(lg.turn_team, team)

    def test_full_charge_fires_by_itself(self):
        lg = logic()
        flat(lg)
        run(lg, 1.6, [0, 0, 0, 0, 1])
        self.assertIn(lg.phase, ("fly", "retreat", "settle"))

    def test_explosion_damages_pushes_and_kills(self):
        lg = logic()
        flat(lg)
        tk = lg.tanks[3]
        tk.hp = 30
        lg._explode(tk.x + 5, tk.y - 5, 46, 70)
        self.assertFalse(tk.alive)
        self.assertTrue(lg.pending)                 # el tanque destruido explota después
        near = lg.tanks[4]
        near.x = lg.tanks[5].x - 30
        hp = near.hp
        lg._explode(near.x - 20, near.y - 2, 26, 45)
        self.assertLess(near.hp, hp)
        self.assertTrue(near.air and near.vx > 0)

    def test_weapon_cycle_skips_empty(self):
        lg = logic()
        team = lg.turn_team
        lg.ammo[team]["racimo"] = 0
        lg.press(team, "shift")
        self.assertEqual(lg.weapon[team], "pesado")
        lg.press(1 - team, "shift")                 # el otro equipo no cambia nada
        self.assertEqual(lg.weapon[1 - team], "cañón")

    def test_ammo_runs_out(self):
        lg = logic()
        flat(lg)
        team = lg.turn_team
        lg.weapon[team] = "pesado"
        run(lg, 0.3, [0, 0, 0, 0, 1])
        lg.held[team] = [0] * 5
        lg.step()
        self.assertEqual(lg.ammo[team]["pesado"], AMMO["pesado"] - 1)

    def test_cluster_splits_in_five(self):
        lg = logic()
        flat(lg, top=990)
        lg.shots = [Shot(50, 1000, 300, 100, -200, "racimo", 0)]
        lg.phase = "fly"
        for _ in range(60):
            lg.step()
        self.assertEqual(sum(s.kind == "bomblet" for s in lg.shots), 5)
        self.assertTrue(any(e[0] == "split" for e in lg.events))

    def test_drill_digs_a_tunnel(self):
        lg = logic()
        flat(lg)
        lg._impact(Shot(1, 1400, 600, 300, 0, "perforador", 0))
        self.assertFalse(lg.terrain.solid(1450, 605))
        self.assertGreater(sum(e[0] == "c" for e in lg.events), 10)

    def test_mine_arms_and_triggers(self):
        lg = logic()
        flat(lg)
        tk = lg.tanks[2]
        hp = tk.hp
        lg.mines = [Mine(9, tk.x + 60, tk.y - 10, 0, 0)]
        run(lg, 2.0)
        self.assertFalse(lg.mines[0].air)
        self.assertEqual(lg.mines[0].trig, None)
        tk.x += 50                                    # pasa al lado
        run(lg, 1.5)
        self.assertEqual(lg.mines, [])
        self.assertLess(tk.hp, hp)

    def test_air_strike_drops_three_bombs_at_the_cursor(self):
        lg = logic()
        flat(lg)
        team = lg.turn_team
        lg.weapon[team] = "bombardeo"
        x0 = lg.cursor
        run(lg, 0.5, [0, 1, 0, 0, 0])                 # las flechas mueven la mira
        self.assertGreater(lg.cursor, x0 + 100)
        run(lg, 0.05, [0, 0, 0, 0, 1])
        bombs = [s for s in lg.shots if s.kind == "bomba"]
        self.assertEqual(len(bombs), 3)
        self.assertAlmostEqual(sum(b.x for b in bombs) / 3, lg.cursor, delta=1)


class SpaceInAirTest(unittest.TestCase):
    def test_press_while_airborne_still_charges_on_landing(self):
        lg = logic()
        flat(lg, 700)
        tk = lg.tanks[lg.active]
        tk.y -= 30
        tk.air = True                                    # cae al apretar
        lg.apply_local(lg.turn_team, [0, 0, 0, 0, 1])
        run(lg, 1.0, None)
        self.assertTrue(lg.charging or lg.phase != "aim")


class TurnTest(unittest.TestCase):
    def test_teams_alternate_and_tanks_rotate(self):
        lg = logic()
        flat(lg)
        seen = []
        for _ in range(8):
            seen.append((lg.turn_team, lg.active))
            lg.timer = 0
            run(lg, SETTLE_MIN + 0.2)
        self.assertEqual([t for t, _ in seen], [0, 1] * 4)
        self.assertEqual(len({a for _, a in seen}), 8)

    def test_dead_tanks_are_skipped(self):
        lg = logic()
        flat(lg)
        for i in lg.team_idx[1][1:]:
            lg.tanks[i].alive = False
        for _ in range(4):
            lg.timer = 0
            run(lg, SETTLE_MIN + 0.2)
            if lg.turn_team == 1:
                self.assertEqual(lg.active, lg.team_idx[1][0])

    def test_last_team_standing_wins(self):
        lg = logic()
        flat(lg)
        for i in lg.team_idx[1]:
            lg.tanks[i].alive = False
        lg.timer = 0
        run(lg, 1.0)
        self.assertTrue(lg.over)
        self.assertEqual(lg.winner, 0)

    def test_water_rises_late(self):
        lg = logic()
        flat(lg)
        lg.turns = SUDDEN_TURNS - 1
        lg.timer = 0
        run(lg, 1.0)
        self.assertLess(lg.water, WATER)


class NetTest(unittest.TestCase):
    def test_snapshot_roundtrip_keeps_terrain_in_sync(self):
        host, guest = logic(seed=8), logic(seed=8)
        host.tanks[0].angle = 40
        host._explode(host.tanks[1].x, host.tanks[1].y + 10, 30, 40)
        snap = json.loads(json.dumps(host.snapshot(host.events)))
        guest.load(snap)
        self.assertEqual(guest.terrain.digest(), host.terrain.digest())
        self.assertNotIn(["desync"], snap["ev"])
        self.assertEqual(guest.positions().keys(), host.positions().keys())
        self.assertEqual(guest.tanks[0].angle, 40)

    def test_missing_carve_is_detected(self):
        host, guest = logic(seed=8), logic(seed=8)
        tk = host.tanks[0]
        host._explode(tk.x, tk.y + 10, 30, 40)                 # en el suelo: cambia el terreno
        snap = json.loads(json.dumps(host.snapshot([])))      # el cráter no viajó
        guest.load(snap)
        self.assertIn(["desync"], snap["ev"])
        self.assertIsNotNone(guest.event_log(["desync"]))

    def test_invalid_states_are_rejected(self):
        lg = logic()
        good = json.loads(json.dumps(lg.snapshot([])))
        for bad in ({}, {**good, "t": []}, {**good, "ph": "x"}, {**good, "tt": 5},
                    {**good, "tm": float("nan")}, {**good, "wp": [99, 0]},
                    {**good, "s": [[1, 2]]}):
            with self.assertRaises(ValueError):
                lg.load(bad)

    def test_held_keys_validation(self):
        lg = logic()
        lg.apply_local(1, [1, 0, 0, 0, 1])
        self.assertEqual(lg.held[1], [1, 0, 0, 0, 1])
        for bad in ("x", [1, 2, 0, 0, 0], [1, 0], None):
            lg.apply_local(1, bad)
            self.assertEqual(lg.held[1], [1, 0, 0, 0, 1])


class GameTest(unittest.TestCase):
    def test_bot_games_finish(self):
        for kind in ("islas", "cañón"):
            lg = Logic({**OPTS, "map": kind, "wind": 2}, 4, 0)
            r = random.Random(4)
            for _ in range(60 * 60 * 20):
                if lg.over:
                    break
                if lg.phase == "aim":
                    team, tk = lg.turn_team, lg.tanks[lg.active]
                    foes = [t for t in lg.tanks if t.alive and t.team != team]
                    if foes:
                        tk.face = 1 if min(foes, key=lambda t: abs(t.x - tk.x)).x > tk.x else -1
                    want = r.uniform(0.3, 1)
                    lg.held[team] = [0, 0, 0, 0, int(lg.power < want)]
                else:
                    lg.held = [[0] * 5, [0] * 5]
                lg.step()
                lg.events.clear()
            self.assertTrue(lg.over, kind)


if __name__ == "__main__":
    unittest.main()
