import itertools
import pathlib
import random
import statistics
import tempfile
import unittest

from readtax.forecast import Forecast, by_page, expected


class Expected(unittest.TestCase):
    def test_one_touch_is_one_page(self):
        mean, deviation = expected([0.25] * 4, 1)
        self.assertAlmostEqual(mean, 1)
        self.assertAlmostEqual(deviation, 0, places=6)

    def test_mean_and_deviation_are_those_of_drawing_lots(self):
        chance = random.Random(4)
        weights = [1 / (rank + 1) for rank in range(300)]
        drawn = [len(set(chance.choices(range(300), weights, k=400))) for _ in range(4000)]
        mean, deviation = expected([weight / sum(weights) for weight in weights], 400)
        self.assertAlmostEqual(mean, statistics.mean(drawn), delta=0.5)
        self.assertAlmostEqual(deviation, statistics.stdev(drawn), delta=0.25)

    def test_they_are_exact_for_few_touches_too(self):
        for rates, touches in (([0.2] * 5, 3), ([0.7, 0.2, 0.1], 4), ([0.5, 0.5], 9), ([0.25] * 4, 6), ([0.9, 0.1], 5)):
            with self.subTest(rates=rates, touches=touches):
                chance = {}
                for hit in itertools.product(range(len(rates)), repeat=touches):
                    pages, odds = len(set(hit)), 1.0
                    for one in hit:
                        odds *= rates[one]
                    chance[pages] = chance.get(pages, 0) + odds
                mean = sum(pages * odds for pages, odds in chance.items())
                spread = sum((pages - mean) ** 2 * odds for pages, odds in chance.items())
                told = expected(rates, touches)
                self.assertAlmostEqual(told[0], mean)
                self.assertAlmostEqual(told[1], spread ** 0.5, places=6)

    def test_no_touch_and_a_single_page(self):
        self.assertEqual(expected([1.0], 0), (0, 0))
        self.assertEqual(expected([1.0], 5), (1, 0))

    def test_objects_on_one_page_share_its_chance(self):
        self.assertEqual(by_page([7, 7, 9], [1, 2, 1]), {7: 0.75, 9: 0.25})
        with self.assertRaises(ValueError):
            by_page([7], [0])


class HeldAgainst(unittest.TestCase):
    def test_a_page_owned_before_is_neither_foretold_nor_seen(self):
        told = Forecast("p", 1, {1: 0.5, 2: 0.25, 3: 0.25}, 3, {1, 2}).held_against(before={1}, acquired={2, 90})
        self.assertEqual((told["correct"], told["missed"], told["unexpected"], told["owned before"],
                          told["outside the headers"], told["holds"]), (1, 0, 0, 1, 1, True))

    def test_an_exact_forecast_may_miss_no_page_and_be_surprised_by_three(self):
        foretold = Forecast("p", 1, {page: 0.1 for page in range(10)}, 3, {1})
        self.assertFalse(foretold.held_against(set(), {2})["holds"])
        self.assertTrue(foretold.held_against(set(), {1, 2, 3, 4})["holds"])
        self.assertFalse(foretold.held_against(set(), {1, 2, 3, 4, 5})["holds"])

    def test_a_count_out_of_range_fails_a_blind_one(self):
        foretold = Forecast("p", 1, {page: 1 / 1000 for page in range(1000)}, 1000)
        self.assertTrue(foretold.held_against(set(), set(range(632)))["holds"])
        self.assertFalse(foretold.held_against(set(), set(range(700)))["holds"])

    def test_rounding_does_not_widen_a_sure_forecast(self):
        for rates in ({1: 0.03, 2: 0.97}, {page: 1 / 9766 for page in range(9766)}):
            told = Forecast("p", 1, rates, 1).held_against(set(), {1})
            self.assertEqual((told["low"], told["high"], told["holds"]), (1, 1, True))

    def test_a_forecast_survives_its_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "f.json"
            Forecast("p", 4096, {5: 0.1, 6: 0.9}, 12, {5}).write(path)
            back = Forecast.read(path)
        self.assertEqual((back.rates, back.touches, back.certain), ({5: 0.1, 6: 0.9}, 12, {5}))


if __name__ == "__main__":
    unittest.main()
