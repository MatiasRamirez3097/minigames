import unittest

from games.tateti import Logic


def game(starter=0):
    return Logic({}, 0, starter)


class TatetiTest(unittest.TestCase):
    def test_turns_alternate(self):
        g = game()
        self.assertTrue(g.play(0, 0))
        self.assertEqual(g.turn, 1)
        self.assertFalse(g.play(1, 0), "no se juega dos veces seguidas")

    def test_starter(self):
        self.assertEqual(game(starter=1).turn, 1)

    def test_rejects_invalid_moves(self):
        g = game()
        g.play(4, 0)
        for bad in (4, -1, 9, "3", 2.0, True, None, [1]):
            self.assertFalse(g.play(bad, 1), bad)

    def test_win(self):
        g = game()
        for cell, p in [(0, 0), (3, 1), (1, 0), (4, 1), (2, 0)]:
            self.assertTrue(g.play(cell, p))
        self.assertTrue(g.over)
        self.assertEqual((g.winner, g.win_line), (0, (0, 1, 2)))
        self.assertFalse(g.play(5, 1), "no se juega con la ronda terminada")

    def test_draw(self):
        g = game()
        for cell, p in [(0, 0), (1, 1), (2, 0), (4, 1), (3, 0),
                        (5, 1), (7, 0), (6, 1), (8, 0)]:
            self.assertTrue(g.play(cell, p))
        self.assertTrue(g.over)
        self.assertIsNone(g.winner)


if __name__ == "__main__":
    unittest.main()
