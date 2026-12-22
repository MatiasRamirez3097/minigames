import unittest

from games.cuatro import Logic


def game(size=(7, 6), starter=0):
    return Logic({"size": size}, 0, starter)


def play_all(g, moves):
    for i, col in enumerate(moves):
        assert g.play(col, g.turn), (i, col)


class CuatroTest(unittest.TestCase):
    def test_gravity(self):
        g = game()
        g.play(3, 0)
        g.play(3, 1)
        self.assertEqual(g.grid[5][3], 0)
        self.assertEqual(g.grid[4][3], 1)

    def test_vertical_win(self):
        g = game()
        play_all(g, [0, 1, 0, 1, 0, 1, 0])
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 0)
        self.assertEqual(len(g.win_cells), 4)

    def test_horizontal_win(self):
        g = game()
        play_all(g, [0, 0, 1, 1, 2, 2, 3])
        self.assertEqual(g.winner, 0)

    def test_diagonal_win(self):
        g = game()
        #   . . . X
        #   . . X O
        #   . X O O
        #   X O O X
        play_all(g, [0, 1, 1, 2, 2, 3, 2, 3, 3, 6, 3])
        self.assertTrue(g.over)
        self.assertEqual(g.winner, 0)

    def test_full_column_and_bad_moves(self):
        g = game()
        play_all(g, [0, 0, 0, 0, 0, 0])
        self.assertFalse(g.play(0, g.turn), "columna llena")
        for bad in (-1, 7, "2", None, 1.0, True):
            self.assertFalse(g.play(bad, g.turn), bad)
        self.assertFalse(g.play(1, 1 - g.turn), "fuera de turno")

    def test_draw_on_full_board(self):
        g = game()
        # Filas alternadas A/B: nunca hay más de dos iguales seguidas en ninguna dirección.
        a, b = [0, 0, 1, 1, 0, 0, 1], [1, 1, 0, 0, 1, 1, 0]
        g.grid = [list(a if r % 2 == 0 else b) for r in range(6)]
        g.grid[0][6] = None
        g.turn = 1
        self.assertTrue(g.play(6, 1))
        self.assertTrue(g.over)
        self.assertIsNone(g.winner)

    def test_larger_board(self):
        g = game(size=(9, 7))
        self.assertEqual((g.cols, g.rows), (9, 7))
        self.assertTrue(g.play(8, 0))
        self.assertEqual(g.grid[6][8], 0)


if __name__ == "__main__":
    unittest.main()
