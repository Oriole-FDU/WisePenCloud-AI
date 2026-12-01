"""存储共享的 metadata 条件表达式，不解释 ACL、发布状态或插件语义。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite


class FilterOperator(StrEnum):
    EQ = "eq"
    IN = "in"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"


class FilterCondition(StrEnum):
    AND = "and"
    OR = "or"
    NOT = "not"


@dataclass(frozen=True, slots=True)
class MetadataFilter:
    """单项字段条件；key 是 metadata 内的相对路径。"""

    key: str
    value: str | int | float | bool | list[str] | list[int]
    operator: FilterOperator = FilterOperator.EQ

    def validate_value(self) -> None:
        """校验两个存储后端共用的值域；字段路径规则由各后端负责。"""
        value = self.value
        if self.operator is FilterOperator.EQ:
            if type(value) in (str, int, bool) or (
                type(value) is float and isfinite(value)
            ):
                return
            raise ValueError("EQ requires a string, boolean or finite number")
        if self.operator is FilterOperator.IN:
            if isinstance(value, list) and value and type(value[0]) in (str, int):
                if all(type(entry) is type(value[0]) for entry in value):
                    return
            raise ValueError("IN requires a nonempty homogeneous string or integer list")
        if self.operator in (
            FilterOperator.GT, FilterOperator.GTE, FilterOperator.LT, FilterOperator.LTE
        ):
            if type(value) in (int, float) and isfinite(value):
                return
            raise ValueError("range comparisons require a finite number")
        raise ValueError(f"unsupported filter operator: {self.operator}")


@dataclass(frozen=True, slots=True)
class MetadataFilters:
    """递归条件组；非空，NOT 恰好一个子条件，由后端转换边界核对。"""

    filters: list[MetadataFilter | MetadataFilters] = field(default_factory=list)
    condition: FilterCondition = FilterCondition.AND
