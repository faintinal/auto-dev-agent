"""示例单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from calculator import divide


class TestCalculator(unittest.TestCase):
    def test_divide_normal(self) -> None:
        self.assertEqual(divide(10, 2), 5.0)

    def test_divide_by_zero_raises(self) -> None:
        with self.assertRaises(ValueError):
            divide(10, 0)


if __name__ == "__main__":
    unittest.main()
