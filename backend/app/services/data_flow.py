"""跨模块数据流编排服务：实现至少六条跨模块业务联动。"""
from __future__ import annotations

import datetime
from typing import Any, Callable

from app.services.base import BaseModuleService
from app.store import store


class DataFlowService:
    """跨模块数据流编排器。

    每一条数据流代表一个业务规则：
    当某个模块的某条记录执行特定动作时，自动触发另一个模块的业务变更。
    所有数据流注册在 self.flows 中，由 execute_flow 按 flow_id 执行。
    """

    def __init__(self) -> None:
        self.flows: dict[str, dict[str, Any]] = {}

    def register(
        self,
        flow_id: str,
        trigger_module: str,
        trigger_action: str,
        description: str,
        handler: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        """注册一条数据流规则，同时向 BaseModuleService 注册跨模块钩子。"""
        self.flows[flow_id] = {
            "flow_id": flow_id,
            "trigger_module": trigger_module,
            "trigger_action": trigger_action,
            "description": description,
            "handler": handler,
        }
        # 注册到 BaseModuleService 的钩子系统，使业务动作执行后自动触发
        BaseModuleService.register_cross_hook(trigger_module, trigger_action, handler)

    def execute_flow(self, flow_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        """按 flow_id 显式执行一条数据流。"""
        flow = self.flows.get(flow_id)
        if flow is None:
            return {"ok": False, "message": f"未知数据流: {flow_id}"}
        try:
            result = flow["handler"](entry)
            result["flow_id"] = flow_id
            result["description"] = flow["description"]
            return result
        except Exception as exc:
            return {
                "flow_id": flow_id,
                "description": flow["description"],
                "ok": False,
                "message": f"数据流执行异常: {exc}",
            }

    def list_flows(self) -> list[dict[str, Any]]:
        """列出所有已注册的数据流。"""
        return [
            {
                "flow_id": v["flow_id"],
                "trigger_module": v["trigger_module"],
                "trigger_action": v["trigger_action"],
                "description": v["description"],
            }
            for v in self.flows.values()
        ]


# ── 数据流处理函数 ──────────────────────────────────────────────

def flow_evaluation_to_inheritor(entry: dict[str, Any]) -> dict[str, Any]:
    """Flow 1: 传承评估签认后，联动传承人的传承状态。

    当评估记录的状态变为「已签认」时：
    - 根据评估结论变更关联传承人的传承状态
    - 评估合格 → 传承人状态更新为「已认定」
    - 评估不合格 → 传承人异常标记
    """
    inheritor_rows = store.rows("inheritor")
    affected: list[int] = []
    evaluation_name = entry.get("评估对象", "")

    for row in inheritor_rows:
        inheritor_name = row.get("姓名", "")
        if evaluation_name and inheritor_name and inheritor_name in evaluation_name:
            conclusion = entry.get("评估结论", "")
            if "合格" in str(conclusion) or "优秀" in str(conclusion):
                row["status"] = "已认定"
                row["pending"] = False
                row["abnormal"] = False
                row["传承状态"] = "正常传承"
            else:
                row["abnormal"] = True
                row["传承状态"] = "待整改"
            affected.append(int(row.get("id", 0)))

    return {
        "ok": True,
        "message": f"评估签认联动：已更新 {len(affected)} 位传承人状态",
        "affected_entity": "inheritor",
        "affected_ids": affected,
    }


def flow_teaching_to_young_talent(entry: dict[str, Any]) -> dict[str, Any]:
    """Flow 2: 传习活动创建后，实时更新青年培养的学习进度。

    当传习活动审核通过（状态变为「已审核」）时：
    - 查找关联的青年培养学员（指导教师匹配主讲传承人）
    - 更新学习进度增加活动记录
    """
    young_rows = store.rows("young_talent")
    affected: list[int] = []
    teacher = entry.get("主讲传承人", "")
    activity_theme = entry.get("活动主题", "")

    for row in young_rows:
        instructor = row.get("指导教师", "")
        if teacher and instructor and teacher in instructor:
            current_progress = str(row.get("学习进度", ""))
            new_progress = (
                f"{current_progress}; 参训:{activity_theme}"
                if current_progress
                else f"参训:{activity_theme}"
            )
            row["学习进度"] = new_progress
            if row.get("status") == "草稿":
                row["status"] = "学习中"
                row["pending"] = True
            affected.append(int(row.get("id", 0)))

    return {
        "ok": True,
        "message": f"传习活动联动：已更新 {len(affected)} 名学员学习进度",
        "affected_entity": "young_talent",
        "affected_ids": affected,
    }


def flow_exhibition_to_media_coverage(entry: dict[str, Any]) -> dict[str, Any]:
    """Flow 3: 展演审批通过后，自动创建宣传报道草稿。

    当展演状态变为「已批准」时：
    - 自动在宣传报道模块创建草稿记录，绑定本次已审批的方案（展演ID+举办日期）
    - 同一展演同一方案日期只保留一份草稿，重复审批不重复建稿
    - 若方案调整时指定了新稿经手人，新草稿由其领用
    """
    media_rows = store.rows("media_coverage")
    exhibition_name = entry.get("展演名称", "")
    exhibition_project = entry.get("参展项目", "")
    exhibition_id = entry.get("id")
    plan_date = entry.get("举办日期")

    # 同一展演的同一方案日期已有草稿时不再重复创建
    if exhibition_id is not None:
        for row in media_rows:
            if row.get("关联展演ID") == exhibition_id and row.get("方案日期") == plan_date:
                return {
                    "ok": True,
                    "message": f"展演审批联动：现行方案已有报道草稿（ID={row.get('id')}），不再重复创建",
                    "affected_entity": "media_coverage",
                    "affected_ids": [int(row.get("id", 0))],
                }

    new_id = max((int(r.get("id", 0)) for r in media_rows), default=0) + 1
    handler = str(entry.get("宣传稿经手人") or "").strip() or "待指定"
    new_media = {
        "id": new_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "报道主题": f"非遗展演：{exhibition_name}",
        "媒体名称": "待指定",
        "报道类型": "展演报道",
        "发布日期": datetime.date.today().isoformat(),
        "覆盖范围": "本地",
        "社会反响": "待采集",
        "存档链接": "",
        "备注说明": f"由展演「{exhibition_project}」审批通过自动生成",
        "关联展演ID": exhibition_id,
        "方案日期": plan_date,
        "经手人": handler,
        "领用回执": {"状态": "未领用", "经手人": "", "对应方案日期": ""},
        "采访纪要": None,
        "收录历史": [],
        "交接记录": [],
        "_triggered_by": "exhibition",
        "_triggered_by_id": exhibition_id,
    }
    media_rows.append(new_media)

    return {
        "ok": True,
        "message": f"展演审批联动：已创建宣传报道草稿（ID={new_id}，方案日期 {plan_date}）",
        "affected_entity": "media_coverage",
        "affected_ids": [new_id],
    }


def flow_exhibition_adjust_to_media(entry: dict[str, Any]) -> dict[str, Any]:
    """Flow 7: 展演调整方案退回待审批后，联动宣传报道旧稿的领用回执。

    当展演状态由「已批准」回退为「待审批」时：
    - 若负责人调整方案时指定了新的宣传稿经手人，旧稿领用回执作废，
      后续需办理改期稿交接，由新经手人接收采访纪要
    - 未指定新经手人时视为仍由原编辑续编，回执保持有效
    """
    media_rows = store.rows("media_coverage")
    exhibition_id = entry.get("id")
    new_handler = str(entry.get("宣传稿经手人") or "").strip()
    affected: list[int] = []

    if new_handler:
        for row in media_rows:
            if row.get("关联展演ID") != exhibition_id:
                continue
            receipt = row.get("领用回执") or {}
            if receipt.get("状态") == "有效" and receipt.get("经手人") != new_handler:
                receipt["状态"] = "已失效"
                receipt["作废原因"] = f"展演方案调整，改由{new_handler}接手"
                row["领用回执"] = receipt
                affected.append(int(row.get("id", 0)))

    if not new_handler:
        message = "展演调整联动：未指定新稿经手人，旧稿回执保持有效（原编辑续编）"
    elif affected:
        message = f"展演调整联动：已作废 {len(affected)} 份旧稿领用回执，待交接给{new_handler}"
    else:
        message = "展演调整联动：无待作废的旧稿领用回执"
    return {
        "ok": True,
        "message": message,
        "affected_entity": "media_coverage",
        "affected_ids": affected,
    }


def flow_skill_archive_to_digitization(entry: dict[str, Any]) -> dict[str, Any]:
    """Flow 4: 技艺建档归档后，自动更新数字化采集的关联状态。

    当技艺建档状态变为「已归档」时：
    - 更新关联的数字化采集单的存储介质信息
    - 标记采集单的关联状态
    """
    digit_rows = store.rows("digitization")
    affected: list[int] = []
    skill_name = entry.get("技艺名称", "")
    storage_medium = entry.get("存储介质", "")

    for row in digit_rows:
        target = row.get("采集对象", "")
        if skill_name and target and (skill_name in target or target in skill_name):
            row["存储位置"] = f"已归档至档案库（关联:{skill_name}）"
            row["备注说明"] = f"关联建档记录ID={entry.get('id')}，存储介质:{storage_medium}"
            affected.append(int(row.get("id", 0)))

    return {
        "ok": True,
        "message": f"技艺建档联动：已更新 {len(affected)} 条数字化采集关联状态",
        "affected_entity": "digitization",
        "affected_ids": affected,
    }


def flow_grant_to_donation(entry: dict[str, Any]) -> dict[str, Any]:
    """Flow 5: 扶贫申报拨付后，自动更新社会捐赠的关联记录。

    当扶持申报状态变为「已拨付」时：
    - 查找相关的社会捐赠记录
    - 更新捐赠使用方向和记录
    """
    donation_rows = store.rows("donation")
    affected: list[int] = []
    grant_project = entry.get("申报项目", "")
    grant_amount = entry.get("申请金额", 0)

    for row in donation_rows:
        use_direction = row.get("使用方向", "")
        if grant_project and (grant_project in str(use_direction) or not use_direction):
            row["使用方向"] = f"{grant_project}扶持项目（金额:{grant_amount}万）"
            row["备注说明"] = f"关联扶持申报ID={entry.get('id')}，已拨付"
            row["公示状态"] = "已公示"
            affected.append(int(row.get("id", 0)))

    return {
        "ok": True,
        "message": f"扶持拨付联动：已更新 {len(affected)} 条社会捐赠记录",
        "affected_entity": "donation",
        "affected_ids": affected,
    }


def flow_patrol_to_site_protection(entry: dict[str, Any]) -> dict[str, Any]:
    """Flow 6: 巡查记录签认后，联动保护区域的复查状态。

    当巡查记录状态变为「已签认」时：
    - 更新关联保护区域的巡查频率和复查状态
    - 标记发现问题为待整改
    """
    site_rows = store.rows("site_protection")
    affected: list[int] = []
    patrol_area = entry.get("巡查区域", "")
    patrol_problem = entry.get("发现问题", "")

    for row in site_rows:
        region_name = row.get("区域名称", "")
        if patrol_area and region_name and (patrol_area in region_name or region_name in patrol_area):
            row["巡查频率"] = f"最近巡查：{datetime.date.today().isoformat()}"
            row["备注说明"] = f"巡查记录ID={entry.get('id')}：{patrol_problem}"
            if patrol_problem and patrol_problem != "":
                row["abnormal"] = True
            affected.append(int(row.get("id", 0)))

    return {
        "ok": True,
        "message": f"巡查签认联动：已更新 {len(affected)} 处保护区域复查状态",
        "affected_entity": "site_protection",
        "affected_ids": affected,
    }


# ── 单例初始化 ──────────────────────────────────────────────────

data_flow_service = DataFlowService()

# Flow 1: 评估签认 → 传承人状态
data_flow_service.register(
    "eval-to-inheritor",
    "evaluation", "签认结论",
    "传承评估签认后自动联动传承人传承状态: 合格→已认定, 不合格→标记异常",
    flow_evaluation_to_inheritor,
)

# Flow 2: 传习活动 → 青年培养
data_flow_service.register(
    "teaching-to-young",
    "teaching_activity", "审核记录",
    "传习活动审核后实时更新青年培养学员的学习进度",
    flow_teaching_to_young_talent,
)

# Flow 3: 展演审批 → 宣传报道
data_flow_service.register(
    "exhibition-to-media",
    "exhibition", "审批展演",
    "展演审批通过后自动创建宣传报道草稿（绑定本次已审批方案）",
    flow_exhibition_to_media_coverage,
)

# Flow 7: 展演调整方案 → 宣传报道旧稿回执
data_flow_service.register(
    "exhibition-adjust-media",
    "exhibition", "调整方案",
    "展演调整方案退回待审批后联动宣传报道旧稿领用回执: 指定新稿经手人则旧回执作废待交接, 未指定则原编辑续编",
    flow_exhibition_adjust_to_media,
)

# Flow 4: 技艺建档 → 数字化采集
data_flow_service.register(
    "skill-to-digitization",
    "skill_archive", "审核归档",
    "技艺建档归档后自动更新数字化采集关联状态",
    flow_skill_archive_to_digitization,
)

# Flow 5: 扶贫拨付 → 社会捐赠
data_flow_service.register(
    "grant-to-donation",
    "grant_apply", "执行拨付",
    "扶持申报拨付后自动更新社会捐赠关联记录",
    flow_grant_to_donation,
)

# Flow 6: 巡查签认 → 保护区域
data_flow_service.register(
    "patrol-to-site",
    "patrol_log", "签认巡查",
    "巡查记录签认后联动保护区域复查状态",
    flow_patrol_to_site_protection,
)