import unittest

from games.minas import Logic, mine_count


def game(size=(9, 9), density=0.17, seed=42, starter=0):
    return Logic({"size": size, "density": density}, seed, starter)


class MinasTest(unittest.TestCase):
    def test_same_seed_same_board(self):
        a, b = game(seed=7), game(seed=7)
        self.assertEqual(a.mines, b.mines)
        self.assertNotEqual(a.mines, game(seed=8).mines)

    def test_mine_count_is_odd(self):
        for w, h in ((9, 9), (12, 12), (16, 16)):
            for d in (0.12, 0.17, 0.22):
                n = mine_count(w, h, d)
                self.assertEqual(n % 2, 1, (w, h, d))
                self.assertEqual(len(game(size=(w, h), density=d).mines), n)

    def test_finding_mine_keeps_turn(self):
        g = game()
        r, c = sorted(g.mines)[0]
        self.assertTrue(g.play([r, c], 0))
        self.assertEqual(g.found, [1, 0])
        self.assertEqual(g.turn, 0)
        self.assertFalse(g.play([r, c], 0), "ya destapada")

    def test_number_passes_turn(self):
        g = game()
        safe = next((r, c) for r in range(9) for c in range(9)
                    if (r, c) not in g.mines and g.near[r][c] > 0)
        self.assertTrue(g.play(list(safe), 0))
        self.assertEqual(g.turn, 1)
        self.assertEqual(g.last_revealed, [safe])

    def test_zero_cascades_without_revealing_mines(self):
        g = game(density=0.12)
        zero = next(((r, c) for r in range(9) for c in range(9)
                     if (r, c) not in g.mines and g.near[r][c] == 0), None)
        self.assertIsNotNone(zero)
        g.play(list(zero), 0)
        self.assertGreater(len(g.last_revealed), 1)
        for r, c in g.last_revealed:
            self.assertNotIn((r, c), g.mines)

    def test_majority_wins(self):
        g = game()
        for i, (r, c) in enumerate(sorted(g.mines)[:g.need]):
            self.assertFalse(g.over)
            self.assertTrue(g.play([r, c], 0))
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 0)

    def test_rejects_malformed(self):
        g = game()
        for bad in (None, 3, [1], [1, 2, 3], [9, 0], [0, 9], [-1, 0], ["1", 2], [True, 0], (1, 2)):
            self.assertFalse(g.play(bad, 0), bad)
        self.assertFalse(g.play([0, 0], 1), "fuera de turno")


if __name__ == "__main__":
    unittest.main()
