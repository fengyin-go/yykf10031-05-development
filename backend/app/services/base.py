"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。

跨模块联动机制：
- run_action 执行后自动触发已注册的数据流钩子（cross_module_hooks）。
- 钩子由 data_flow 模块在初始化时注册，实现品牌下多个模块之间的业务联动。
"""
from __future__ import annotations

from typing import Any, Callable

from app.store import store


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    # 跨模块联动钩子注册表（类变量，全局共享）
    # 结构: {(trigger_module, trigger_action): [callback]}
    cross_module_hooks: dict[tuple[str, str], list[Callable[[dict[str, Any]], dict[str, Any]]]] = {}

    @classmethod
    def register_cross_hook(
        cls,
        trigger_module: str,
        trigger_action: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        """注册跨模块联动钩子：当 trigger_module 执行 trigger_action 后触发 handler。"""
        key = (trigger_module, trigger_action)
        if key not in cls.cross_module_hooks:
            cls.cross_module_hooks[key] = []
        cls.cross_module_hooks[key].append(handler)

    @classmethod
    def get_cross_hooks(
        cls, trigger_module: str, trigger_action: str
    ) -> list[Callable[[dict[str, Any]], dict[str, Any]]]:
        """获取指定触发条件下的所有跨模块钩子。"""
        return cls.cross_module_hooks.get((trigger_module, trigger_action), [])

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """执行动作并返回 (记录, 消息)；跨模块联动结果由 run_action_with_flows 提供。"""
        entry, message, _ = self.run_action_with_flows(entry_id, action, values)
        return entry, message

    def run_action_with_flows(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        """执行动作，完成后自动触发已注册的跨模块数据流钩子。

        返回 (记录, 消息, 联动结果列表)。钩子只在这里执行一次，
        路由层直接复用返回值，不再重复触发。
        """
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", []
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", []
        old_status = entry["status"]
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS

        # ---- 跨模块数据流触发 ----
        # 只有状态真正变更时才触发钩子，避免重复触发
        flow_results: list[dict[str, Any]] = []
        if old_status != target:
            hooks = self.get_cross_hooks(self.MODULE, action)
            for handler in hooks:
                try:
                    result = handler(entry)
                    if isinstance(result, dict):
                        flow_results.append(result)
                except Exception:
                    pass  # 跨模块钩子异常不应阻断主流程

        return entry, f"{self.ENTITY}已{action}", flow_results

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
