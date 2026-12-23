import unittest

from games import artilleria as ar
from games.artilleria import AMMO, H, W, Logic

OPTS = {"rounds": 2, "terrain": True, "wind": 4}


def fresh(seed=3, opts=OPTS, starter=0):
    return Logic(dict(opts), seed, starter)


class TestArtilleria(unittest.TestCase):
    def test_terrain_is_deterministic_and_tanks_rest_on_it(self):
        a, b = fresh(9), fresh(9)
        self.assertEqual(a.ground, b.ground)
        self.assertNotEqual(a.ground, fresh(10).ground)
        for x, y in a.tanks:
            self.assertTrue(40 <= x <= W - 40)
            self.assertAlmostEqual(y, min(a.ground_at(i) for i in range(int(x) - 8, int(x) + 9)),
                                   delta=0.01)
        self.assertTrue(all(H * 0.25 <= g <= H for g in a.ground))

    def test_invalid_moves(self):
        lg = fresh()
        for bad in ([45, 60], [45.0, 60, "normal"], [200, 60, "normal"], [45, 5, "normal"],
                    [45, 60, "laser"], [True, 60, "normal"], "x", None):
            self.assertFalse(lg.play(bad, 0), bad)
        self.assertFalse(lg.play([45, 60, "normal"], 1))     # no es su turno
        self.assertEqual(lg.nmoves, 0)

    def test_turn_passes_and_wind_changes_from_seed(self):
        lg = fresh()
        winds = [lg.wind]
        self.assertTrue(lg.play([90, 10, "normal"], 0))      # tiro casi vertical, flojo
        self.assertEqual(lg.turn, 1)
        winds.append(lg.wind)
        twin = fresh()
        twin.play([90, 10, "normal"], 0)
        self.assertEqual(twin.wind, lg.wind)
        self.assertTrue(all(-4 <= w <= 4 for w in winds))
        self.assertEqual(fresh(opts=dict(OPTS, wind=0)).wind, 0)

    def test_crater_and_damage(self):
        lg = fresh(opts=dict(OPTS, wind=0))
        lg.ground = [300.0] * W
        lg.tanks = [[100.0, 300.0], [400.0, 300.0]]
        hurt = lg._blast(400, 300, 26, 40)
        self.assertEqual(hurt[0], 0)
        self.assertGreater(hurt[1], 30)                      # justo encima
        self.assertAlmostEqual(lg.ground[400], 326, delta=0.01)
        self.assertEqual(lg.ground[300], 300)
        lg._settle()
        self.assertGreater(lg.tanks[1][1], 300)              # el tanque cayó al cráter

    def test_simulations_are_identical(self):
        moves = [([50, 72, "normal"], 0), ([130, 70, "racimo"], 1),
                 ([60, 80, "excavadora"], 0), ([120, 66, "pesado"], 1),
                 ([45, 69, "normal"], 0), ([140, 74, "normal"], 1)]
        a, b = fresh(21), fresh(21)
        for move, p in moves:
            if a.over or p != a.turn:
                break
            self.assertTrue(a.play(list(move), p))
            self.assertTrue(b.play(list(move), p))
            self.assertEqual(a.digest(), b.digest())
            self.assertEqual(a.last_shot["blasts"], b.last_shot["blasts"])

    def test_cluster_splits_into_five(self):
        lg = fresh(opts=dict(OPTS, wind=0))
        lg.play([60, 70, "racimo"], 0)
        shot = lg.last_shot
        self.assertEqual(len(shot["paths"]), 6)              # el principal y 5 bombitas
        self.assertEqual(lg.ammo[0]["racimo"], AMMO["racimo"] - 1)
        self.assertTrue(all(b[3] == ar.BLAST["racimo"][0] for b in shot["blasts"]))

    def test_ammo_runs_out(self):
        lg = fresh(opts=dict(OPTS, wind=0))
        lg.turn = 0
        self.assertTrue(lg.play([90, 10, "pesado"], 0))
        lg.turn = 0
        self.assertFalse(lg.play([90, 10, "pesado"], 0))     # tenía 1 solo

    def test_direct_hit_and_rounds(self):
        lg = fresh(opts=dict(OPTS, wind=0, rounds=1))
        lg.hp[1] = 5
        # Buscar un tiro que le pegue al rival barriendo la potencia.
        for power in range(30, 101):
            probe = fresh(opts=dict(OPTS, wind=0, rounds=1))
            probe.hp[1] = 5
            probe.play([45, power, "normal"], 0)
            if probe.over:
                break
        self.assertTrue(probe.over, "ningún tiro a 45° llegó al rival")
        self.assertEqual((probe.winner, probe.score), (0, [1, 0]))
        self.assertEqual(probe.last_shot["round_end"], 0)

    def test_new_round_after_kill(self):
        lg = fresh(opts=dict(OPTS, wind=0, rounds=2))
        old = list(lg.ground)
        lg.hp[1] = 1
        for power in range(30, 101):
            probe = fresh(opts=dict(OPTS, wind=0, rounds=2))
            probe.hp[1] = 1
            probe.play([45, power, "normal"], 0)
            if probe.score[0]:
                break
        self.assertEqual(probe.score, [1, 0])
        self.assertFalse(probe.over)
        self.assertEqual(probe.round, 2)
        self.assertEqual(probe.hp, [100, 100])
        self.assertNotEqual(probe.ground, old)
        self.assertEqual(probe.turn, 1)                      # la ronda 2 la empieza el otro
        self.assertEqual(probe.last_shot["pre_ground"], old)


if __name__ == "__main__":
    unittest.main()
