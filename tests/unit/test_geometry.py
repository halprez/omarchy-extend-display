import itertools
import unittest

from extend_display.geometry import SIDES, Placement, Rect, layout, logical_size, virtual_size

LAPTOP = Rect("laptop", 0, 0, 1920, 1080)


def positions(rects):
    return {key: (rect.x, rect.y) for key, rect in rects.items()}


class Size(unittest.TestCase):
    def test_quarter_turns_swap_width_and_height(self):
        for rotation, size in ((0, (1920, 1080)), (90, (1080, 1920)),
                               (180, (1920, 1080)), (270, (1080, 1920))):
            with self.subTest(rotation):
                self.assertEqual(virtual_size((1920, 1080), rotation), size)

    def test_logical_size_divides_by_scale_after_rotating(self):
        self.assertEqual(logical_size((1920, 1080), 90, 1.5), (720, 1280))


class Layout(unittest.TestCase):
    def test_each_side(self):
        expected = {
            "left": {"v": (0, 0), "laptop": (1280, 0)},
            "right": {"laptop": (0, 0), "v": (1920, 0)},
            "above": {"v": (0, 0), "laptop": (0, 720)},
            "below": {"laptop": (0, 0), "v": (0, 1080)},
        }
        for side, result in expected.items():
            with self.subTest(side):
                placed = layout([LAPTOP], [Placement("v", (1280, 720), side)])
                self.assertEqual(positions(placed), result)

    def test_order_goes_outwards(self):
        placed = layout(
            [LAPTOP],
            [Placement("near", (800, 600), "left"), Placement("far", (1000, 600), "left")],
        )
        self.assertEqual(
            positions(placed), {"far": (0, 0), "near": (1000, 0), "laptop": (1800, 0)}
        )

    def test_touches_the_outermost_monitor_of_uneven_own_monitors(self):
        own = [LAPTOP, Rect("second", 1920, 300, 1280, 720)]
        placed = layout(own, [Placement("v", (800, 600), "right")])
        self.assertEqual(positions(placed)["v"], (3200, 300))

    def test_every_combination_starts_at_origin_without_overlaps(self):
        own = [Rect("a", 500, 200, 1920, 1080), Rect("b", 2420, 0, 1080, 1920)]
        for first, second in itertools.product(SIDES, repeat=2):
            with self.subTest(first=first, second=second):
                rects = list(layout(own, [
                    Placement("v", (1080, 1920), first),
                    Placement("w", (2560, 720), second),
                ]).values())
                self.assertEqual(min(r.x for r in rects), 0)
                self.assertEqual(min(r.y for r in rects), 0)
                for a, b in itertools.combinations(rects, 2):
                    self.assertFalse(
                        a.x < b.x + b.width and b.x < a.x + a.width
                        and a.y < b.y + b.height and b.y < a.y + a.height,
                        (a, b),
                    )


if __name__ == "__main__":
    unittest.main()
