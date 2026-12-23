import json
import unittest

from games.escuadron import (COLS, HALF, PORTALS, ROWS, SPAWNS, TILE, Logic, Tank,
                             tile_center, Bullet)

OPTS = {"waves": 5, "difficulty": "normal", "lives": 3, "maze": False}


def make(seed=7, **kw):
    o = dict(OPTS)
    o.update(kw)
    return Logic(o, seed, 0)


def run(lg, ticks):
    for _ in range(ticks):
        lg.step()


class MapTest(unittest.TestCase):
    def test_symmetric_and_connected(self):
        for seed in range(25):
            for maze in (False, True):
                lg = make(seed, maze=maze)
                for r in range(ROWS):
                    for c in range(COLS):
                        self.assertEqual(lg.steel[r][c], lg.steel[r][COLS - 1 - c])
                grid = [[2 if lg.steel[r][c] else 0 for c in range(COLS)] for r in range(ROWS)]
                self.assertTrue(Logic._connected(grid), (seed, maze))

    def test_spawns_and_portals_clear(self):
        for seed in range(25):
            lg = make(seed, maze=True)
            for c, r in SPAWNS + PORTALS:
                self.assertTrue(lg.tile_clear(c, r), (seed, c, r))

    def test_same_seed_same_map(self):
        self.assertEqual(make(3).bricks, make(3).bricks)
        self.assertNotEqual(make(3).bricks, make(4).bricks)


class MoveTest(unittest.TestCase):
    def test_player_moves_and_stops_at_wall(self):
        lg = make()
        lg.bricks = [[False] * len(row) for row in lg.bricks]
        lg.steel = [[False] * COLS for _ in range(ROWS)]
        lg.phase, lg.rest = "break", 999          # sin enemigos en el camino
        t = lg.players[0]
        x0 = t.x
        lg.apply_local(0, "Left")
        run(lg, 30)
        self.assertLess(t.x, x0 - 20)
        self.assertEqual(t.d, 3)
        run(lg, 600)                          # hasta la pared izquierda
        self.assertAlmostEqual(t.x, HALF, delta=1)

    def test_players_block_each_other(self):
        lg = make()
        lg.bricks = [[False] * len(row) for row in lg.bricks]
        a, b = lg.players
        lg.apply_local(0, "Right")
        run(lg, 600)
        self.assertLessEqual(a.x, b.x - 2 * HALF + 0.01)

    def test_bad_input_ignored(self):
        lg = make()
        lg.apply_local(0, "Diagonal")
        self.assertEqual(lg.players[0].intent, "")


class ShootTest(unittest.TestCase):
    def setUp(self):
        self.lg = make()
        self.lg.bricks = [[False] * len(row) for row in self.lg.bricks]
        self.lg.steel = [[False] * COLS for _ in range(ROWS)]
        self.lg.phase, self.lg.rest = "break", 999    # sin oleadas

    def test_one_bullet_at_a_time(self):
        lg = self.lg
        lg.press(0, "space")
        lg.players[0].cool = 0
        lg.press(0, "space")
        self.assertEqual(sum(1 for b in lg.bullets if b.owner == 0), 1)

    def test_bullet_breaks_bricks(self):
        lg = self.lg
        t = lg.players[0]
        c, r = int(t.x // TILE), int(t.y // TILE) - 4
        for j in (0, 1):
            for i in (0, 1):
                lg.bricks[2 * r + j][2 * c + i] = True
        lg.press(0, "space")
        run(lg, 60)
        left = sum(lg.bricks[2 * r + j][2 * c + i] for j in (0, 1) for i in (0, 1))
        self.assertLess(left, 4)
        self.assertTrue(any(e[0] == "brick" for e in lg.events))

    def test_bullet_hits_half_brick(self):
        """Medio ladrillo (solo la mitad de arriba del casillero) también se rompe."""
        lg = self.lg
        e = Tank(*tile_center(8, 4), 1, "explorador", 50)
        e.tx, e.ty = e.x, e.y
        lg.enemies.append(e)
        lg.bricks[8][18] = lg.bricks[8][19] = True        # fila de arriba del casillero (9, 4)
        lg.players[0].x, lg.players[0].y = tile_center(2, 20)
        lg.players[1].x, lg.players[1].y = tile_center(27, 20)
        lg._update_dist()
        e.d, e.breach = 1, True                           # quiere ir a la derecha
        run(lg, 60 * 3)
        self.assertTrue(lg.tile_clear(9, 4))

    def test_kill_enemy_counts(self):
        lg = self.lg
        t = lg.players[0]
        e = Tank(t.x, t.y - 5 * TILE, 2, "explorador", 99)
        e.tx, e.ty = e.x, e.y
        e.cool = 99
        lg.enemies.append(e)
        lg.press(0, "space")
        run(lg, 40)
        self.assertNotIn(e, lg.enemies)
        self.assertEqual(lg.kills, [1, 0])

    def test_armored_needs_three(self):
        lg = self.lg
        t = lg.players[0]
        e = Tank(t.x, t.y - 5 * TILE, 2, "blindado", 99)
        e.tx, e.ty, e.cool = e.x, e.y, 99
        e.spawn = 0
        lg.enemies.append(e)
        for shot in range(3):
            self.assertIn(e, lg.enemies)
            lg.players[0].cool = 0
            lg.press(0, "space")
            run(lg, 40)
            e.x, e.y = e.tx, e.ty                  # que no se mueva
        self.assertNotIn(e, lg.enemies)

    def test_no_friendly_fire(self):
        lg = self.lg
        a, b = lg.players
        b.x, b.y = a.x, a.y - 4 * TILE
        b.shield = 0
        lg.press(0, "space")
        run(lg, 60)
        self.assertTrue(b.alive)

    def test_enemy_bullet_kills_and_lives_drop(self):
        lg = self.lg
        a = lg.players[0]
        a.shield = 0
        lg.bullets.append(Bullet(500, a.x, a.y - 30, 2, "e", 200, 0, 7))
        run(lg, 30)
        self.assertFalse(a.alive)
        lives = lg.lives
        run(lg, 200)                               # reaparece y gasta una vida
        self.assertTrue(a.alive)
        self.assertEqual(lg.lives, lives - 1)
        self.assertGreater(a.shield, 0)

    def test_shield_power_absorbs(self):
        lg = self.lg
        a = lg.players[0]
        a.shield = 0
        lg.powerups.append([300, "escudo", a.x, a.y, 10])
        run(lg, 1)
        self.assertEqual(a.hits, 1)
        lg.bullets.append(Bullet(501, a.x, a.y - 30, 2, "e", 200, 0, 7))
        run(lg, 30)
        self.assertTrue(a.alive)
        self.assertEqual(a.hits, 0)


class WaveTest(unittest.TestCase):
    def test_waves_grow_and_boss_every_five(self):
        lg = make()
        self.assertLess(len(lg._wave_list(1)), len(lg._wave_list(6)))
        self.assertIn("jefe", lg._wave_list(5))
        self.assertNotIn("jefe", lg._wave_list(4))

    def test_enemies_spawn_and_hunt(self):
        lg = make(seed=11)
        run(lg, int(60 * 6))
        self.assertEqual(lg.wave, 1)
        self.assertTrue(lg.enemies)
        e = lg.enemies[0]
        d0 = min(abs(e.x - t.x) + abs(e.y - t.y) for t in lg.players)
        for t in lg.players:
            t.shield = 999                         # que no se mueran mientras miramos
        run(lg, 60 * 6)
        live = [x for x in lg.enemies if x.id == e.id]
        if live:
            d1 = min(abs(live[0].x - t.x) + abs(live[0].y - t.y) for t in lg.players)
            self.assertLess(d1, d0)

    def test_survive_all_waves(self):
        lg = make(waves=2)
        for t in lg.players:
            t.shield = 1e9
        ticks = 0
        while not lg.over and ticks < 60 * 300:
            for e in lg.enemies:                   # el equipo es imbatible: los borra
                if e.spawn <= 0:
                    e.hp = 0
            lg.enemies = [e for e in lg.enemies if e.hp > 0]
            lg.step()
            ticks += 1
        self.assertTrue(lg.over and lg.won, (lg.wave, ticks))
        self.assertEqual(lg.progress(), 2)
        self.assertIn("sobrevivieron", lg.result_text())

    def test_lose_when_out_of_lives(self):
        lg = make(lives=1)
        lg.phase, lg.rest = "break", 999
        for t in lg.players:
            t.shield = 0
            t.alive = False
            t.respawn = 0
        lg.lives = 0
        lg.step()
        self.assertTrue(lg.over)
        self.assertFalse(lg.won)

    def test_enemies_cannot_dig_steel(self):
        """Simulación larga: ningún enemigo queda adentro de una pared."""
        lg = make(seed=5, maze=True, difficulty="difícil")
        for t in lg.players:
            t.shield = 1e9
        run(lg, 60 * 40)
        for e in lg.enemies:
            self.assertFalse(lg.solid_at(e.x - HALF + 0.5, e.y - HALF + 0.5,
                                         e.x + HALF - 0.5, e.y + HALF - 0.5), (e.x, e.y))


class NetTest(unittest.TestCase):
    def test_snapshot_roundtrip(self):
        host = make(seed=9)
        for t in host.players:
            t.shield = 1e9
        run(host, 60 * 8)
        snap = json.loads(json.dumps(host.snapshot([])))
        guest = make(seed=9)
        guest.load(snap)
        self.assertEqual(guest.bricks, host.bricks)
        self.assertEqual(guest.steel, host.steel)
        self.assertEqual(guest.wave, host.wave)
        self.assertEqual(set(guest.positions()), set(host.positions()))
        self.assertLess(len(json.dumps(snap)), 2500)

    def test_bad_snapshot_rejected(self):
        lg = make()
        snap = lg.snapshot([])
        for bad in ({**snap, "sb": "zz"}, {**snap, "p": [[1, 2]]}, {**snap, "e": [[1, 99, 0, 0, 0, 1, 0]]},
                    {**snap, "p": [[float("nan"), 1, 0, 1, 0, ""]] * 2}):
            with self.assertRaises(ValueError):
                lg.load(bad)


if __name__ == "__main__":
    unittest.main()
