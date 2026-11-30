"""
全市场横截面选股策略
====================

和 TechnicalStrategy（单只股票时间序列 → 每根 K 线一个信号）不同，
横截面策略每个调仓日在**全市场**里打分排序，直接给出"目标持仓列表"。
回测由 backtest/cross_section.py 驱动，实时由 execution/runner.py 驱动。
"""

from strategies.cross_section.small_cap_ai import SmallCapAIFactorStrategy  # noqa: F401

__all__ = ["SmallCapAIFactorStrategy"]
