"""宣传报道领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

领域差异（改期稿办理流程）：
- 「登记纪要」：编辑为稿件登记采访纪要并领用稿件，回执绑定登记时的方案日期；
- 「改期稿交接」：展演改期重新获批后，把旧方案稿件的采访纪要移交到
  重新审批后的那版稿。旧稿回执已失效的，交接给获准接手的新稿经手人；
  回执仍有效（仍由原编辑续编）的，纪要并入新方案稿件、经手人不变；
- 「审核收录」：收录前核对关联展演的现行方案——展演须已批准且稿件
  对应现行方案日期；收录时绑定本次已审批方案并追加收录历史，不覆盖旧记录。
"""
from __future__ import annotations

import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class MediaCoverageService(BaseModuleService):
    MODULE = "media_coverage"
    ENTITY = "报道记录"
    OPERATION_TERM = "审核收录"
    LIST_FIELDS = ["报道主题", "媒体名称", "报道类型", "发布日期", "覆盖范围", "社会反响", "存档链接", "备注说明"]
    REQUIRED_FIELDS = ["报道主题", "媒体名称", "报道类型"]
    STATUS_ORDER = ["草稿", "待审核", "已收录", "已下线"]
    ACTION_RULES = {"审核收录": "已收录", "修正信息": "草稿", "下线处理": "已下线"}
    NEGATIVE_ACTIONS = ["下线处理"]

    # 不改状态、由本类自行办理的动作
    EXTRA_ACTIONS = ["登记纪要", "改期稿交接"]

    def run_action_with_flows(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        values = values or {}
        if action == "登记纪要":
            return self._register_minutes(entry_id, values)
        if action == "改期稿交接":
            return self._handover_minutes(entry_id, values)
        if action == "审核收录":
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档", []
            ok, message = self._verify_current_plan(entry)
            if not ok:
                return None, message, []
            self._bind_acceptance(entry)
        return super().run_action_with_flows(entry_id, action, values)

    # ── 登记纪要 ────────────────────────────────────────────────

    def _register_minutes(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        """编辑登记采访纪要：纪要绑定稿件对应的方案日期，并签发领用回执。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", []
        if entry.get("status") not in ("草稿", "待审核"):
            return None, f"稿件当前状态为「{entry.get('status')}」，不能登记采访纪要", []
        content = str(values.get("纪要内容") or "").strip()
        editor = str(values.get("采编编辑") or "").strip()
        if not content:
            return None, "登记纪要需填写纪要内容", []
        if not editor:
            return None, "登记纪要需填写采编编辑", []
        today = datetime.date.today().isoformat()
        plan_date = entry.get("方案日期")
        entry["采访纪要"] = {
            "内容": content,
            "登记编辑": editor,
            "登记时间": today,
            "对应方案日期": plan_date,
            "状态": "在办",
        }
        entry["经手人"] = editor
        entry["领用回执"] = {
            "状态": "有效",
            "经手人": editor,
            "领用时间": today,
            "对应方案日期": plan_date,
        }
        date_note = f"（对应方案日期：{plan_date}）" if plan_date else ""
        return entry, f"采访纪要已登记{date_note}，{editor}已领用稿件", []

    # ── 改期稿交接 ──────────────────────────────────────────────

    def _handover_minutes(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        """把旧方案稿件的采访纪要移交到重新审批后的那版稿。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", []
        minutes = entry.get("采访纪要")
        if not minutes or minutes.get("状态") != "在办":
            return None, "该稿件没有在办采访纪要，无需交接", []
        exhibition_id = entry.get("关联展演ID")
        if exhibition_id is None:
            return None, "该稿件未关联展演方案，不能办理改期稿交接", []
        exhibition = store.find("exhibition", int(exhibition_id))
        if exhibition is None:
            return None, f"关联展演 {exhibition_id} 不存在或已归档", []
        if exhibition.get("status") != "已批准":
            return None, (
                f"展演「{exhibition.get('展演名称')}」方案尚未重新审批"
                f"（当前：{exhibition.get('status')}），不能办理改期稿交接"
            ), []
        current_date = exhibition.get("举办日期")
        if entry.get("方案日期") == current_date:
            return None, "稿件已对应展演现行方案，无需交接", []
        target = self._find_plan_draft(exhibition_id, current_date, exclude_id=entry_id)
        if target is None:
            return None, (
                f"未找到对应 {current_date} 新方案的稿件，"
                "请先完成展演重新审批生成新稿"
            ), []

        receipt = entry.get("领用回执") or {}
        source_editor = str(minutes.get("登记编辑") or "")
        today = datetime.date.today().isoformat()
        if receipt.get("状态") == "已失效":
            # 回执已失效：纪要当场交接给获准接手的新稿经手人
            new_handler = (
                str(values.get("接手人") or "").strip()
                or str(exhibition.get("宣传稿经手人") or "").strip()
                or ("" if target.get("经手人") in (None, "", "待指定") else str(target.get("经手人")))
            )
            if not new_handler:
                return None, "旧稿领用回执已失效，需指定获准接手的新稿经手人", []
            mode = "交接"
        else:
            # 回执仍有效：仍由原编辑续编，纪要并入重新审批后的那版稿
            new_handler = source_editor
            mode = "续编并入"

        # 纪要迁入新方案稿件，保留原方案日期备查
        target["采访纪要"] = {
            **minutes,
            "状态": "在办",
            "交接自": entry.get("id"),
            "原方案日期": entry.get("方案日期"),
        }
        target["经手人"] = new_handler
        target["领用回执"] = {
            "状态": "有效",
            "经手人": new_handler,
            "领用时间": today,
            "对应方案日期": current_date,
        }
        # 原稿纪要和原活动日期仍保留在旧稿凭据中，仅标记已交接
        minutes["状态"] = "已交接"
        record = {
            "时间": today,
            "从稿件": entry.get("id"),
            "到稿件": target.get("id"),
            "接手人": new_handler,
            "方式": mode,
            "原方案日期": entry.get("方案日期"),
        }
        entry.setdefault("交接记录", []).append(record)
        target.setdefault("交接记录", []).append(record)
        return entry, (
            f"采访纪要已{mode}至新方案稿件 #{target.get('id')}"
            f"（方案日期 {current_date}，经手人：{new_handler}）"
        ), []

    # ── 审核收录前的方案核对与收录凭据 ──────────────────────────

    def _verify_current_plan(self, entry: dict[str, Any]) -> tuple[bool, str]:
        """收录前核对关联展演的现行方案；未关联展演的历史稿件直接放行。"""
        exhibition_id = entry.get("关联展演ID")
        if exhibition_id is None:
            return True, ""
        exhibition = store.find("exhibition", int(exhibition_id))
        if exhibition is None:
            return False, f"关联展演 {exhibition_id} 不存在或已归档，不能收录"
        if exhibition.get("status") != "已批准":
            return False, (
                f"展演「{exhibition.get('展演名称')}」方案尚未获批"
                f"（当前：{exhibition.get('status')}），旧稿不能作为新方案收录"
            )
        plan_date = entry.get("方案日期")
        current_date = exhibition.get("举办日期")
        if plan_date and plan_date != current_date:
            return False, (
                f"稿件对应 {plan_date} 旧方案，展演现行方案已改期为 {current_date}，"
                "请先办理改期稿交接再收录新方案稿件"
            )
        return True, ""

    def _bind_acceptance(self, entry: dict[str, Any]) -> None:
        """收录时绑定本次已审批的方案，收录历史只追加、不覆盖。"""
        exhibition_id = entry.get("关联展演ID")
        if exhibition_id is None:
            return
        exhibition = store.find("exhibition", int(exhibition_id))
        if exhibition is None:
            return
        receipt = {
            "展演ID": exhibition.get("id"),
            "展演名称": exhibition.get("展演名称"),
            "方案日期": exhibition.get("举办日期"),
            "收录时间": datetime.date.today().isoformat(),
        }
        entry["收录凭据"] = receipt
        entry.setdefault("收录历史", []).append(receipt)

    def _find_plan_draft(
        self, exhibition_id: Any, plan_date: Any, exclude_id: int | None = None
    ) -> dict[str, Any] | None:
        """查找同一展演、对应该方案日期的另一份稿件。"""
        for row in store.rows(self.MODULE):
            if exclude_id is not None and int(row.get("id", 0)) == exclude_id:
                continue
            if row.get("关联展演ID") == exhibition_id and row.get("方案日期") == plan_date:
                return row
        return None
