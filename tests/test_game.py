import unittest

from game import Game


class GameTest(unittest.TestCase):
    def test_x_starts_first_round_and_turns_alternate(self):
        g = Game()
        self.assertEqual(g.turn, "X")
        self.assertTrue(g.play(0, "X"))
        self.assertEqual(g.turn, "O")
        self.assertFalse(g.play(1, "X"), "X no puede jugar dos veces")

    def test_rejects_invalid_cells(self):
        g = Game()
        g.play(4, "X")
        for bad in (4, -1, 9, "3", 2.0, True, None):
            self.assertFalse(g.play(bad, "O"), bad)

    def test_win_detection_and_score(self):
        g = Game()
        for cell, mark in [(0, "X"), (3, "O"), (1, "X"), (4, "O"), (2, "X")]:
            self.assertTrue(g.play(cell, mark))
        self.assertTrue(g.over)
        self.assertEqual(g.winner, "X")
        self.assertEqual(g.win_line, (0, 1, 2))
        self.assertEqual(g.score["X"], 1)
        self.assertFalse(g.play(5, "O"), "no se juega con la ronda terminada")

    def test_draw(self):
        g = Game()
        # X O X / X O O / O X X
        for cell, mark in [(0, "X"), (1, "O"), (2, "X"), (4, "O"), (3, "X"),
                           (5, "O"), (7, "X"), (6, "O"), (8, "X")]:
            self.assertTrue(g.play(cell, mark))
        self.assertTrue(g.over)
        self.assertIsNone(g.winner)
        self.assertEqual(g.score["draw"], 1)

    def test_starter_alternates_between_rounds(self):
        g = Game()
        g.new_round()
        self.assertEqual((g.round, g.turn, g.cells), (2, "O", [""] * 9))
        g.new_round()
        self.assertEqual(g.turn, "X")


if __name__ == "__main__":
    unittest.main()
