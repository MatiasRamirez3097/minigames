import unittest

from games.dots import Logic


def game(n=3, starter=0):
    return Logic({"size": n}, 0, starter)


class DotsTest(unittest.TestCase):
    def test_line_switches_turn(self):
        g = game()
        self.assertTrue(g.play(["h", 0, 0], 0))
        self.assertEqual(g.turn, 1)
        self.assertFalse(g.play(["h", 0, 0], 1), "línea ya trazada")

    def test_closing_box_gives_extra_turn(self):
        g = game()
        g.play(["h", 0, 0], 0)
        g.play(["h", 1, 0], 1)
        g.play(["v", 0, 0], 0)
        self.assertEqual(g.turn, 1)
        self.assertTrue(g.play(["v", 0, 1], 1))
        self.assertEqual(g.boxes[0][0], 1)
        self.assertEqual(g.count, [0, 1])
        self.assertEqual(g.turn, 1, "cerró un cuadrado: vuelve a jugar")

    def test_one_line_can_close_two_boxes(self):
        g = game()
        for mv in (["h", 0, 0], ["h", 1, 0], ["v", 0, 0],
                   ["h", 0, 1], ["h", 1, 1], ["v", 0, 2]):
            g.play(mv, g.turn)
        p = g.turn
        g.play(["v", 0, 1], p)
        self.assertEqual(g.last_boxes, [(0, 0), (0, 1)])
        self.assertEqual(g.count[p], 2)

    def test_rejects_malformed_moves(self):
        g = game()
        for bad in (None, 3, "h", ["x", 0, 0], ["h", 0], ["h", 4, 0], ["h", 0, 3],
                    ["v", 3, 0], ["v", 0, 4], ["h", "0", 0], ["h", True, 0], ("h", 0, 0)):
            self.assertFalse(g.play(bad, 0), bad)

    def test_full_game_ends_with_winner(self):
        g = game(n=2)
        moves = [["h", r, c] for r in range(3) for c in range(2)] + \
                [["v", r, c] for r in range(2) for c in range(3)]
        for mv in moves:
            self.assertTrue(g.play(mv, g.turn), mv)
        self.assertTrue(g.over)
        self.assertEqual(sum(g.count), 4)
        if g.count[0] != g.count[1]:
            self.assertEqual(g.winner, 0 if g.count[0] > g.count[1] else 1)
        else:
            self.assertIsNone(g.winner)


if __name__ == "__main__":
    unittest.main()
