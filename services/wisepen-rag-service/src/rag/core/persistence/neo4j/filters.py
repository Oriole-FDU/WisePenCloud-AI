"""把来源 metadata 条件编译为参数化 Cypher，不解释业务字段。"""

from rag.core.filters import (
    FilterCondition,
    FilterOperator,
    MetadataFilter,
    MetadataFilters,
)

_CYPHER_OPERATORS = {
    FilterOperator.EQ: "=",
    FilterOperator.IN: "IN",
    FilterOperator.GT: ">",
    FilterOperator.GTE: ">=",
    FilterOperator.LT: "<",
    FilterOperator.LTE: "<=",
}


def compile_filters(filters: MetadataFilters) -> tuple[str, dict[str, object]]:
    """来源变量固定为 s；缺失属性不匹配，NOT 则按布尔取反处理。"""
    parameters: dict[str, object] = {}

    def compile_item(item: MetadataFilter | MetadataFilters) -> str:
        if isinstance(item, MetadataFilters):
            if not item.filters:
                raise ValueError("metadata filter groups must not be empty")

            children = [compile_item(child) for child in item.filters]

            if item.condition is FilterCondition.NOT:
                if len(children) != 1:
                    raise ValueError("NOT requires exactly one child")
                return f"NOT ({children[0]})"

            if item.condition not in (FilterCondition.AND, FilterCondition.OR):
                raise ValueError(f"unsupported filter condition: {item.condition}")
            # 用 AND / OR 连接子表达式
            return "(" + f" {item.condition.value.upper()} ".join(children) + ")"

        if not item.key or "." in item.key:
            raise ValueError("Neo4j metadata filters require a nonempty flat key")

        item.validate_value()
        operator = _CYPHER_OPERATORS[item.operator]
        # 每个条件占两个参数位：键名与取值
        index = len(parameters) // 2
        parameters[f"key_{index}"] = f"meta_{item.key}"
        parameters[f"value_{index}"] = item.value
        # 缺失属性时 coalesce 兜底为 false
        return f"coalesce(s[$key_{index}] {operator} $value_{index}, false)"

    expression = compile_item(filters)
    return expression, parameters
