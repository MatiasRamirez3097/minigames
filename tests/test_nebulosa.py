import json
import math
import unittest

from games.nebulosa import (BOSS_Y, GUN_COOLDOWN, H, SPAWN, TICK, W, Boss, Enemy, Logic, Shot)

OPTS = {"sectors": 3, "difficulty": "normal", "lives": 3}


def make(seed=7, **kw):
    o = dict(OPTS)
    o.update(kw)
    return Logic(o, seed, 0)


def run(lg, ticks):
    for _ in range(ticks):
        lg.step()


def quiet(lg):
    """Sin oleadas ni jefe: para probar cosas sueltas."""
    lg.phase, lg.rest = "break", 1e9


class ShipTest(unittest.TestCase):
    def test_move_and_clamp(self):
        lg = make()
        s = lg.local_state(0)
        for _ in range(600):
            s = lg.local_move(0, s, {"Left", "Up"})
        self.assertEqual((s[0], s[1]), (10, 14))
        lg.apply_local(0, s)
        self.assertEqual((lg.ships[0].x, lg.ships[0].y), (10, 14))

    def test_stale_generation_ignored(self):
        lg = make()
        sh = lg.ships[1]
        old = (100.0, 100.0, 0, sh.gen)
        sh.gen += 1                                  # reapareció
        lg.apply_local(1, old)
        self.assertNotEqual((sh.x, sh.y), (100.0, 100.0))
        # el invitado, al ver la nave nueva, toma la posición del juego
        s = lg.local_move(1, old, set())
        self.assertEqual((s[0], s[1], s[3]), (round(sh.x, 1), round(sh.y, 1), sh.gen))

    def test_bad_input_ignored(self):
        lg = make()
        for bad in ("x", [1, 2], [float("nan"), 1, 1, 0], None, [1, 2, 3, "a"]):
            lg.apply_local(0, bad)
        self.assertEqual((lg.ships[0].x, lg.ships[0].y), SPAWN[0])

    def test_fire_levels(self):
        for level, count in ((0, 1), (1, 2), (2, 3), (3, 5)):
            lg = make()
            quiet(lg)
            lg.ships[0].level = level
            lg.apply_local(0, (200, 400, 1, 0))
            lg.step()
            self.assertEqual(sum(1 for b in lg.pshots if b.owner == 0), count, level)
        lg.step()
        run(lg, int(GUN_COOLDOWN / TICK) + 1)
        self.assertGreater(len(lg.pshots), 5)

    def test_kill_enemy_scores(self):
        lg = make()
        quiet(lg)
        sh = lg.ships[0]
        e = Enemy(500, "zumbador", sh.x, sh.y - 120)
        lg.enemies.append(e)
        lg.apply_local(0, (sh.x, sh.y, 1, 0))
        run(lg, 30)
        self.assertNotIn(e, lg.enemies)
        self.assertEqual(lg.score[0], 50)

    def test_bullet_kills_and_respawn(self):
        lg = make()
        quiet(lg)
        sh = lg.ships[0]
        sh.shield = 0
        lg.eshots.append(Shot(900, sh.x, sh.y - 20, 0, 200))
        run(lg, 20)
        self.assertFalse(sh.alive)
        lives = lg.lives
        run(lg, int(2 / TICK))
        self.assertTrue(sh.alive)
        self.assertEqual(lg.lives, lives - 1)
        self.assertEqual(sh.gen, 1)
        self.assertGreater(sh.shield, 0)

    def test_death_lowers_weapon(self):
        lg = make()
        quiet(lg)
        sh = lg.ships[0]
        sh.shield, sh.level, sh.special = 0, 2, "laser"
        lg._kill_ship(0, sh)
        self.assertEqual((sh.level, sh.special), (1, ""))

    def test_shield_item_absorbs(self):
        lg = make()
        quiet(lg)
        sh = lg.ships[0]
        sh.shield = 0
        lg.items.append([1, "escudo", sh.x, sh.y])
        lg.step()
        self.assertEqual(sh.hits, 1)
        lg.eshots.append(Shot(901, sh.x, sh.y - 20, 0, 200))
        run(lg, 20)
        self.assertTrue(sh.alive)
        self.assertEqual(sh.hits, 0)

    def test_pulse_clears_bullets(self):
        lg = make()
        quiet(lg)
        for k in range(50):
            lg.eshots.append(Shot(1000 + k, 50 + k * 5, 100, 0, 10))
        e = Enemy(600, "zumbador", 200, 100)
        lg.enemies.append(e)
        lg.press(1, "shift")
        self.assertEqual(lg.eshots, [])
        self.assertNotIn(e, lg.enemies)
        self.assertEqual(lg.ships[1].pulses, 1)
        lg.press(1, "shift"); lg.press(1, "shift")
        self.assertEqual(lg.ships[1].pulses, 0)

    def test_laser_and_missiles(self):
        lg = make()
        quiet(lg)
        sh = lg.ships[0]
        sh.special, sh.special_t = "laser", 10
        e = Enemy(601, "fragata", sh.x + 5, 100)
        e.phase = 100
        lg.enemies.append(e)
        lg.apply_local(0, (sh.x, sh.y, 1, 0))
        hp = e.hp
        run(lg, 30)
        self.assertTrue(sh.laser_on)
        self.assertLess(e.hp, hp)
        self.assertFalse(lg.pshots)                  # el láser no tira balas
        sh.special = "misiles"
        e2 = Enemy(602, "fragata", 40, 120)
        e2.phase = 120
        lg.enemies.append(e2)
        run(lg, 120)
        self.assertTrue(any(b.kind == 1 for b in lg.pshots) or e2.hp < e2.maxhp)


class EnemyTest(unittest.TestCase):
    def test_formation_drop(self):
        lg = make(seed=3)
        quiet(lg)
        lg.forms[77] = [5, 0, 0.0, 0.0]
        for k in range(5):
            e = Enemy(700 + k, "zumbador", 100 + k * 30, 100)
            e.form = 77
            lg.enemies.append(e)
        for e in list(lg.enemies):
            lg._hurt_enemy(e, 99, 0)
        self.assertEqual(len(lg.items), 1)
        self.assertNotIn(77, lg.forms)

    def test_kamikaze_dives_at_player(self):
        lg = make()
        quiet(lg)
        sh = lg.ships[0]
        e = Enemy(800, "kamikaze", sh.x + 80, 20)
        e.vy = 90
        lg.enemies.append(e)
        d0 = math.hypot(e.x - sh.x, e.y - sh.y)
        run(lg, 70)
        self.assertLess(math.hypot(e.x - sh.x, e.y - sh.y), d0 - 100)

    def test_mine_bursts(self):
        lg = make()
        quiet(lg)
        lg.eshots.append(Shot(950, 200, 100, 0, 60, kind=2))
        run(lg, int(1.7 / TICK))
        self.assertEqual(sum(1 for b in lg.eshots if b.kind == 0), 6)
        self.assertTrue(any(ev[0] == "mine" for ev in lg.events))

    def test_sector_spawns_waves_then_boss(self):
        lg = make(seed=11)
        for sh in lg.ships:
            sh.shield = 1e9
        run(lg, int(10 / TICK))
        self.assertEqual(lg.phase, "waves")
        self.assertTrue(lg.enemies)
        kinds = {e.kind for e in lg.enemies}
        self.assertTrue(kinds)
        run(lg, int(60 / TICK))
        self.assertEqual(lg.phase, "boss")
        self.assertIsNotNone(lg.boss)
        self.assertEqual(lg.boss.kind, "crucero")


class BossTest(unittest.TestCase):
    def boss(self, kind):
        lg = make()
        quiet(lg)
        lg.phase = "boss"
        lg.boss = Boss(kind, 1.0)
        for sh in lg.ships:
            sh.shield = 1e9
        return lg

    def test_boss_enters_then_shoots(self):
        for kind in ("crucero", "nucleo", "colmena"):
            lg = self.boss(kind)
            bo = lg.boss
            lg.pshots.append(Shot(5, bo.x, bo.y + 10, 0, 0, 0, 0, 50))
            lg.step()
            self.assertEqual(bo.hp, bo.maxhp, kind)      # invulnerable mientras entra
            run(lg, int(5 / TICK))
            self.assertFalse(bo.entering)
            self.assertAlmostEqual(bo.y, BOSS_Y, delta=20)
            self.assertTrue(lg.eshots, kind)

    def test_phases_and_patterns(self):
        lg = self.boss("nucleo")
        run(lg, int(4 / TICK))
        bo = lg.boss
        bo.hp = bo.maxhp * 0.2
        self.assertEqual(bo.phase(), 2)
        lg.eshots.clear()
        run(lg, 60)
        self.assertGreater(len(lg.eshots), 30)        # espirales de cuatro brazos

    def test_cruiser_beam_kills(self):
        lg = self.boss("crucero")
        run(lg, int(4 / TICK))
        bo = lg.boss
        bo.hp = bo.maxhp * 0.2
        sh = lg.ships[0]
        sh.shield = 0
        bo.beam_t = 0
        lg.eshots.clear()
        seen = set()
        for _ in range(int(5 / TICK)):
            lg.eshots.clear()                          # solo nos interesa el rayo
            sh.x = bo.x + math.tan(math.radians(bo.beam_a)) * (sh.y - bo.y - 22) \
                if bo.beam == 2 else sh.x
            lg.step()
            seen.add(bo.beam)
            if not sh.alive:
                break
        self.assertIn(2, seen)
        self.assertFalse(sh.alive)

    def test_hive_spawns_from_hatches_until_broken(self):
        lg = self.boss("colmena")
        run(lg, int(10 / TICK))
        self.assertTrue(any(e.kind == "zumbador" for e in lg.enemies))
        bo = lg.boss
        for k in range(3):
            lg._hurt_part(bo, k, 999, 0)
        lg.enemies.clear()
        run(lg, int(8 / TICK))
        self.assertFalse(any(e.kind == "zumbador" for e in lg.enemies))
        self.assertEqual(lg.score[0], 1500)

    def test_boss_kill_next_sector_and_win(self):
        lg = self.boss("crucero")
        run(lg, int(4 / TICK))
        lg._hurt_boss(lg.boss, 1e9, 0)
        self.assertIsNone(lg.boss)
        self.assertEqual((lg.sector, lg.phase), (2, "break"))
        self.assertEqual(len(lg.items), 2)
        lg.sector = 3
        lg.boss = Boss("colmena", 1.0)
        lg.boss.entering = False
        lg._hurt_boss(lg.boss, 1e9, 1)
        self.assertTrue(lg.over and lg.won)
        self.assertEqual(lg.progress(), 3)
        self.assertIn("atravesaron", lg.result_text())

    def test_lose(self):
        lg = make(lives=1)
        quiet(lg)
        lg.lives = 0
        for sh in lg.ships:
            sh.shield = 0
            lg._kill_ship(0, sh)
        lg.step()
        self.assertTrue(lg.over and not lg.won)


class NetTest(unittest.TestCase):
    def test_roundtrip(self):
        host = make(seed=9)
        for sh in host.ships:
            sh.shield = 1e9
        run(host, int(70 / TICK))
        self.assertIsNotNone(host.boss)
        run(host, int(8 / TICK))
        snap = json.loads(json.dumps(host.snapshot([])))
        guest = make(seed=9)
        guest.load(snap)
        self.assertEqual(set(guest.positions()), set(host.positions()))
        self.assertEqual(guest.boss.kind, host.boss.kind)
        self.assertLess(len(json.dumps(snap)), 12000)

    def test_bad_snapshot(self):
        lg = make()
        snap = lg.snapshot([])
        for bad in ({**snap, "s": [[1, 2]]}, {**snap, "e": [[1, 99, 0, 0, 1, 1]]},
                    {**snap, "B": [0, 1, 2, 3, 4, [1], 0, 0, 0, 0]},
                    {**snap, "s": [[float("inf"), 1, 1, 0, 0, 0, "", 2, 0]] * 2}):
            with self.assertRaises(ValueError):
                lg.load(bad)


if __name__ == "__main__":
    unittest.main()
