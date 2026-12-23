import json
import math
import unittest

from games import hockey as hk
from games.hockey import H, HOME, MR, PR, W, Logic

OPTS = {"goals": 3, "speed": 650, "goal": 96}


def served(serve=0):
    lg = Logic(dict(OPTS), 1, serve)
    while lg.puck is None:
        lg.step()
    return lg


class TestHockey(unittest.TestCase):
    def test_serve_goes_to_starter_half(self):
        self.assertGreater(served(0).puck[1], H / 2)
        self.assertLess(served(1).puck[1], H / 2)

    def test_mallet_stays_in_own_half(self):
        lg = Logic(OPTS, 1, 0)
        s = lg.local_state(0)
        for _ in range(200):
            s = lg.local_move(0, s, {"Up", "Left"})
        self.assertAlmostEqual(s[0], MR, delta=0.2)
        self.assertGreaterEqual(s[1], H / 2 + MR - 0.1)
        lg.apply_local(1, (W * 3, H))           # basura: se acota a su mitad
        self.assertLessEqual(lg.targets[1][1], H / 2 - MR)
        lg.apply_local(1, ("x", 1))             # inválido: se ignora
        lg.apply_local(1, (float("nan"), 1))
        self.assertLessEqual(lg.targets[1][0], W - MR)

    def test_mallet_follows_with_max_speed(self):
        lg = Logic(OPTS, 1, 0)
        x0 = lg.mallets[0][0]
        lg.apply_local(0, (MR, HOME[0][1]))     # objetivo lejos de golpe
        lg.step()
        moved = x0 - lg.mallets[0][0]
        self.assertAlmostEqual(moved, hk.FOLLOW_SPEED / 60, delta=0.01)

    def test_moving_mallet_hits_harder(self):
        speeds = []
        for reach in (2, 200):                   # empujón lento contra golpe a fondo
            lg = served(0)
            x, y = lg.puck[0], lg.puck[1]
            lg.mallets[0] = [x, y + MR + PR + 1]
            lg.targets[0] = [x, y + MR + PR + 1 - reach]
            for _ in range(4):
                lg.step()
            speeds.append(math.hypot(lg.puck[2], lg.puck[3]))
            self.assertLess(lg.puck[3], 0)       # sale hacia el rival
        self.assertGreater(speeds[1], speeds[0] * 1.5)

    def test_wall_bounce_and_friction(self):
        lg = served(0)
        lg.mallets = [[30, H - 30], [30, 30]]
        lg.targets = [list(m) for m in lg.mallets]
        lg.puck = [W - 40, H * 0.7, 400.0, 0.0]
        for _ in range(20):
            lg.step()
        self.assertLess(lg.puck[2], 0)           # rebotó en la pared derecha
        self.assertLess(abs(lg.puck[2]), 400)
        self.assertTrue(PR <= lg.puck[0] <= W - PR)

    def test_goal_through_mouth_and_bounce_beside_it(self):
        lg = served(0)
        lg.mallets = [[30, H - 30], [30, 30]]
        lg.targets = [list(m) for m in lg.mallets]
        lg.puck = [W / 2, 60, 0.0, -500.0]       # derecho al arco de arriba
        for _ in range(30):
            lg.step()
            if lg.score[0]:
                break
        self.assertEqual(lg.score, [1, 0])
        self.assertIsNone(lg.puck)
        self.assertEqual(lg.serve, 1)            # saca el que recibió el gol
        self.assertIn("goal", [e[0] for e in lg.events])
        # Al costado del arco rebota.
        while lg.puck is None:
            lg.step()
        lg.puck = [40, 60, 0.0, -500.0]
        for _ in range(30):
            lg.step()
        self.assertEqual(lg.score, [1, 0])
        self.assertGreater(lg.puck[3], 0)

    def test_post_deflects(self):
        lg = served(0)
        lg.mallets = [[30, H - 30], [30, 30]]
        lg.targets = [list(m) for m in lg.mallets]
        post = W / 2 - lg.goal_w / 2
        lg.puck = [post + 3, 50, 0.0, -400.0]
        for _ in range(30):
            lg.step()
            if lg.score[0] or lg.puck[3] > 0:
                break
        self.assertTrue(lg.score[0] == 1 or lg.puck[3] > 0)

    def test_match_ends(self):
        lg = served(0)
        lg.mallets = [[30, H - 30], [30, 30]]
        lg.targets = [list(m) for m in lg.mallets]
        for _ in range(3):
            while lg.puck is None:
                lg.step()
            lg.puck = [W / 2, H / 2 - 40, 0.0, -600.0]
            for _ in range(60):
                lg.step()
                if lg.puck is None or lg.over:
                    break
        self.assertTrue(lg.over)
        self.assertEqual((lg.score, lg.winner), ([3, 0], 0))

    def test_snapshot_roundtrip_and_garbage(self):
        host = served(0)
        host.puck[2:] = [120.0, -200.0]
        for _ in range(10):
            host.step()
        guest = Logic(dict(OPTS), 1, 0)
        guest.load(json.loads(json.dumps(host.snapshot())))
        self.assertEqual(guest.positions().keys(), host.positions().keys())
        self.assertAlmostEqual(guest.puck[0], host.puck[0], delta=0.1)
        good = host.snapshot()
        for bad in ({}, dict(good, pk=[1, 2]), dict(good, m=[[1, 2]]),
                    dict(good, pk=[float("inf"), 0, 0, 0])):
            with self.assertRaises(ValueError):
                guest.load(bad)


if __name__ == "__main__":
    unittest.main()
