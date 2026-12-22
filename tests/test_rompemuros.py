import json
import unittest

from games import rompemuros as rm
from games.rompemuros import H, PAD_Y, POWERS, W, WALL_N, Logic

OPTS = {"goals": 3, "speed": 300, "powers": True}


def started(opts=OPTS, seed=7):
    lg = Logic(dict(opts), seed, 0)
    while lg.pause:
        lg.step()
    lg.step()
    return lg


class TestRompemuros(unittest.TestCase):
    def test_layout_is_point_symmetric(self):
        lg = Logic(OPTS, 123, 0)
        pos = {(round(x + w / 2), round(y + h / 2)): p for x, y, w, h, p, _ in lg.bricks}
        self.assertTrue(pos)
        for (cx, cy), power in pos.items():
            self.assertEqual(pos.get((W - cx, H - cy), "falta"), power)

    def test_same_seed_same_layout(self):
        self.assertEqual(Logic(OPTS, 5, 0).bricks, Logic(OPTS, 5, 0).bricks)
        no_powers = Logic(dict(OPTS, powers=False), 5, 0)
        self.assertTrue(all(b[4] is None for b in no_powers.bricks))

    def test_balls_appear_held_after_pause(self):
        lg = started()
        self.assertEqual(len(lg.balls), 2)
        self.assertTrue(all(b.held for b in lg.balls))
        self.assertTrue(lg.launch(0))
        self.assertFalse(lg.launch(0))          # ya no tiene bola sostenida

    def test_auto_launch(self):
        lg = started()
        for _ in range(rm.AUTO_LAUNCH + 2):
            lg.step()
        self.assertTrue(all(not b.held for b in lg.balls))

    def test_paddle_angle_depends_on_hit_point(self):
        lg = started()
        lg.balls = []
        results = []
        for off in (-30, 0, 30):
            ball = rm.Ball(99, 1)
            ball.held = False
            ball.x, ball.y = lg.pad_x[0] + off, PAD_Y[0] - rm.R - 2
            ball.vx, ball.vy = 0.0, 300.0
            lg.balls = [ball]
            lg._advance(ball, 1 / 60)
            results.append((ball.vx, ball.vy, ball.owner))
        (lvx, lvy, _), (cvx, cvy, _), (rvx, rvy, owner) = results
        self.assertLess(lvx, 0)
        self.assertAlmostEqual(cvx, 0, delta=1)
        self.assertGreater(rvx, 0)
        self.assertTrue(lvy < 0 and cvy < 0 and rvy < 0)
        self.assertEqual(owner, 0)              # la bola pasa a ser del que la pegó

    def test_wall_breaks_then_goal(self):
        lg = started()
        lg.balls = []
        lg.pad_x[0] = 30                       # paleta lejos
        ball = rm.Ball(50, 1)
        ball.held = False
        ball.x, ball.y, ball.vx, ball.vy = W / 2 + 20, H - 80, 0.0, 300.0
        lg.balls = [ball]
        for _ in range(60):
            lg.step()
            if not all(lg.walls[0]):
                break
        self.assertEqual(sum(lg.walls[0]), WALL_N - 1)
        self.assertLess(ball.vy, 0)             # rebotó en el muro
        # Ahora por el hueco: llega al borde y es gol del jugador 1.
        hole = lg.walls[0].index(False)
        x, _, w, _ = lg.wall_rects[0][hole]
        ball.x, ball.y, ball.vx, ball.vy = x + w / 2, H - 60, 0.0, 300.0
        for _ in range(60):
            lg.step()
            if lg.goals[1]:
                break
        self.assertEqual(lg.goals, [0, 1])
        self.assertEqual(lg.balls, [])
        self.assertGreater(lg.pause, 0)

    def test_power_effects(self):
        lg = started()
        lg._power(0, "larga")
        self.assertEqual(lg.pad_w[0], rm.PAD_W_LONG)
        for _ in range(rm.LONG_TICKS + 1):
            lg.tick += 1
            lg.step()
            if lg.pad_w[0] == rm.PAD_W:
                break
        self.assertEqual(lg.pad_w[0], rm.PAD_W)
        n = len(lg.balls)
        lg._power(1, "extra")
        self.assertEqual(len(lg.balls), n + 1)
        lg.walls[0] = [True] * WALL_N
        lg.walls[0][3] = lg.walls[0][6] = False
        lg._power(0, "reparar")
        self.assertEqual(sum(lg.walls[0]), WALL_N - 1)
        lg._power(0, "rapida")
        self.assertTrue(lg.fast_next[0])
        self.assertEqual({e[1] for e in lg.events if e[0] == "pow"}, set(POWERS))

    def test_snapshot_load_roundtrip_through_json(self):
        host = started(seed=11)
        host.launch(0)
        host.launch(1)
        for _ in range(200):
            host.step()
        guest = Logic(dict(OPTS), 11, 0)
        guest.load(json.loads(json.dumps(host.snapshot())))
        self.assertEqual(guest.alive, host.alive)
        self.assertEqual(guest.walls, host.walls)
        self.assertEqual(guest.goals, host.goals)
        self.assertEqual([(b.id, round(b.x, 1)) for b in guest.balls],
                         [(b.id, round(b.x, 1)) for b in host.balls])

    def test_load_rejects_garbage(self):
        lg = Logic(OPTS, 1, 0)
        good = lg.snapshot()
        for bad in ({}, dict(good, c="01"), dict(good, b=[["x"]]), dict(good, w=["1"]),
                    dict(good, p=[[1, 2]])):
            with self.assertRaises(ValueError):
                lg.load(bad)

    def test_full_game_terminates(self):
        # Paletas quietas en el centro: las bolas terminan rompiendo los muros.
        for seed in (1, 2, 3):
            lg = Logic(dict(OPTS), seed, 0)
            for _ in range(60 * 60 * 10):
                lg.step()
                if lg.over:
                    break
            self.assertTrue(lg.over, f"semilla {seed}: {lg.goals}")
            self.assertEqual(max(lg.goals), 3)
            self.assertEqual(lg.goals[lg.winner], 3)
            for b in lg.balls:
                self.assertTrue(0 <= b.x <= W)


if __name__ == "__main__":
    unittest.main()
