import json
import unittest

from games.motos import END_TICKS, READY_TICKS, Logic

OPTS = {"rounds": 3, "size": (20, 12), "speed": (60, 60)}   # 1 casillero por paso


def running(opts=OPTS):
    lg = Logic(dict(opts), 1, 0)
    for _ in range(READY_TICKS):
        lg.step()
    assert lg.phase == "run"
    return lg


class TestMotos(unittest.TestCase):
    def test_start_positions_and_symmetry(self):
        lg = Logic(OPTS, 1, 0)
        (x0, y0), (x1, y1) = lg.heads
        self.assertEqual(y0, y1)
        self.assertEqual(x0, lg.w - 1 - x1)
        self.assertEqual(lg.dirs, [(1, 0), (-1, 0)])

    def test_moves_one_cell_per_step_and_leaves_trail(self):
        lg = running()
        start = tuple(lg.heads[0])
        lg.step()
        self.assertEqual(tuple(lg.heads[0]), (start[0] + 1, start[1]))
        self.assertEqual(lg.trails[0][-2:], [start, tuple(lg.heads[0])])

    def test_no_reverse_and_turn_queue(self):
        lg = running()
        lg.press(0, "Left")                  # hacia atrás: se ignora
        lg.press(0, "Right")                 # la misma dirección: se ignora
        self.assertEqual(len(lg.queues[0]), 0)
        lg.press(0, "Up")
        lg.press(0, "Left")                  # ahora sí vale: gira dos veces seguidas
        lg.press(0, "Right")                 # opuesto al último encolado: se ignora
        self.assertEqual(list(lg.queues[0]), [(0, -1), (-1, 0)])
        x, y = lg.heads[0]
        lg.step()
        lg.step()
        self.assertEqual(lg.heads[0], [x - 1, y - 1])

    def test_wall_crash_gives_round_to_other(self):
        lg = running()
        lg.press(0, "Up")                    # el cian sube y choca contra la pared de arriba
        for _ in range(30):
            lg.step()
            if lg.phase == "end":
                break
        self.assertEqual(lg.alive, [False, True])
        self.assertEqual(lg.score, [0, 1])
        self.assertIn(["round", 1], lg.events)

    def test_head_on_is_draw(self):
        lg = running()
        for _ in range(30):
            lg.step()
            if lg.phase == "end":
                break
        self.assertEqual(lg.alive, [False, False])
        self.assertEqual(lg.score, [0, 0])
        self.assertIn(["round", -1], lg.events)

    def test_new_round_after_pause_and_match_end(self):
        lg = running()
        rounds = 0
        for _ in range(5000):
            if lg.phase == "run" and lg.round_ticks == 0:
                lg.press(0, "Up")            # siempre el cian choca contra la pared
            lg.step()
            if lg.over:
                break
        self.assertTrue(lg.over)
        self.assertEqual(lg.score, [0, 3])
        self.assertEqual(lg.winner, 1)
        self.assertEqual(lg.round, 3)

    def test_trail_cells_are_blocked(self):
        lg = running()
        lg.press(0, "Up"); lg.step()
        lg.press(0, "Left"); lg.step()
        lg.press(0, "Down"); lg.step()
        lg.press(0, "Right"); lg.step()      # vuelve sobre su propia estela
        self.assertFalse(lg.alive[0])

    def test_incremental_snapshots_rebuild_trails(self):
        host = running(dict(OPTS, size=(40, 30)))
        guest = Logic(dict(OPTS, size=(40, 30)), 1, 0)
        guest.load(json.loads(json.dumps(host.snapshot())))
        for i in range(40):
            if i == 5:
                host.press(0, "Up")
            if i == 9:
                host.press(1, "Down")
            host.step()
            if i % 2:
                guest.load(json.loads(json.dumps(host.snapshot())))
        guest.load(json.loads(json.dumps(host.snapshot())))
        self.assertEqual(guest.trails, host.trails)
        self.assertEqual(guest.heads, host.heads)
        # Una ronda nueva reinicia las estelas del invitado.
        host.trails = [[(1, 1)], [(2, 2)]]
        host.round += 1
        guest.load(host.snapshot(full=True))
        self.assertEqual(guest.trails, [[(1, 1)], [(2, 2)]])

    def test_load_rejects_garbage(self):
        lg = Logic(OPTS, 1, 0)
        good = lg.snapshot(full=True)
        for bad in ({}, dict(good, h=[[99, 0, 1, 0, 1], [0, 0, 1, 0, 1]]),
                    dict(good, h=[[1, 1, 2, 0, 1], [0, 0, 1, 0, 1]]),
                    dict(good, c=[[1], []]), dict(good, c=[[500, 500], []])):
            with self.assertRaises(ValueError):
                lg.load(bad)


if __name__ == "__main__":
    unittest.main()
