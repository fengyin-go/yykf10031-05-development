"""展演组织领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

领域差异：
- 「调整方案」随动作提交调整后的方案字段（举办日期、场地等），状态回退待审批；
- 调整时可指定「新稿经手人」，供宣传报道模块决定旧稿采访纪要的交接方式。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ExhibitionService(BaseModuleService):
    MODULE = "exhibition"
    ENTITY = "展演计划"
    OPERATION_TERM = "审批展演"
    LIST_FIELDS = ["展演名称", "参展项目", "举办日期", "举办场地", "观展人数", "媒体报道", "展演状态", "备注说明"]
    REQUIRED_FIELDS = ["展演名称", "参展项目", "举办日期"]
    STATUS_ORDER = ["草稿", "待审批", "已批准", "已闭幕"]
    ACTION_RULES = {"审批展演": "已批准", "调整方案": "待审批", "闭幕总结": "已闭幕"}
    NEGATIVE_ACTIONS = []

    # 「调整方案」允许随动作更新的方案字段
    ADJUSTABLE_FIELDS = ["举办日期", "举办场地", "观展人数", "媒体报道", "展演状态", "备注说明"]

    def run_action_with_flows(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        if action == "调整方案":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档", []
            values = values or {}
            # 应用调整后的方案字段（如改期后的举办日期），再回退审批状态
            for field in self.ADJUSTABLE_FIELDS:
                new_value = str(values.get(field) or "").strip()
                if new_value:
                    entry[field] = new_value
            # 负责人可指定宣传稿新经手人：指定后旧稿领用回执作废，
            # 留空表示仍由原编辑续编（数据流钩子据此处理回执）
            handler = str(values.get("新稿经手人") or "").strip()
            if handler:
                entry["宣传稿经手人"] = handler
            elif "新稿经手人" in values:
                entry.pop("宣传稿经手人", None)
        return super().run_action_with_flows(entry_id, action, values)
