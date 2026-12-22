"""顯示字串的小工具（只拆字串，不做單位換算）。"""

from __future__ import annotations


def split_unit(value: str) -> tuple[str, str]:
    """"0.865 kW" → ("0.865", "kW")（只在最後一個空白處切開）。"""
    head, _, tail = value.rpartition(" ")
    return (head, tail) if head else (value, "")


def compact_size(label: str) -> str:
    """"2 分 1/4 in" → "2分 1/4 in"（樣稿寫法）。"""
    return label.replace(" 分", "分")
