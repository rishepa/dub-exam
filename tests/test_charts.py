"""Тесты SVG-графиков отчёта (charts.py)."""

from __future__ import annotations

import unittest

from accessminer import charts


class DonutTest(unittest.TestCase):
    def test_full_ring_single_segment(self) -> None:
        # Дуга с совпадающими концами не рисуется, поэтому 100 % должны стать
        # окружностью с толстой обводкой, а не вырожденным path.
        svg = charts.donut(
            [{"label": "Все", "value": 3, "color": charts.AMBER}], caption="Доли"
        )
        self.assertIn("<circle", svg)
        self.assertIn(f'stroke="{charts.AMBER}"', svg)
        self.assertNotIn("A 97.00 97.00 0 1 1", svg)

    def test_partial_segments_still_use_arcs(self) -> None:
        svg = charts.donut(
            [
                {"label": "A", "value": 1, "color": charts.AMBER},
                {"label": "B", "value": 1, "color": charts.SKY},
            ],
            caption="Доли",
        )
        self.assertEqual(svg.count("<path"), 2)

    def test_empty_when_no_values(self) -> None:
        self.assertEqual(charts.donut([], caption="Доли"), "")


if __name__ == "__main__":
    unittest.main()
