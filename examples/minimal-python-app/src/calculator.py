"""示例业务模块：基础金额计算。"""

from __future__ import annotations


def divide(numerator: float, denominator: float) -> float:
    if denominator == 0:
        raise ValueError("除数不能为 0")
    return numerator / denominator
