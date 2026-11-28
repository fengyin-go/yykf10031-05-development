"""展演改期后宣传报道的改期稿交接场景测试。

业务背景：同一场展演在采编期间出现两份日期不同的方案。编辑已为 12 月 10 日
的旧稿登记采访纪要，展演负责人随后调整方案（状态回退待审批）。重新审批之前
旧稿不能作为新方案收录；12 月 17 日获批后，原编辑持旧稿号办理收录时：
- 旧稿领用回执已失效的，当场把纪要交接给获准接手的新稿经手人；
- 仍由原编辑续编的，纪要只能并入重新审批后的那版稿。
收录绑定本次已审批方案，新日期收录不覆盖原日期的收录历史；同名展演的
稿件与纪要按展演各自归属。
"""
from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import service_for
from app.store import store

OLD_DATE = "2026-12-10"
NEW_DATE = "2026-12-17"


def _create_exhibition(name: str, date: str) -> dict:
    svc = service_for("exhibition")
    entry, missing = svc.create_entry({
        "展演名称": name,
        "参展项目": "灯彩扎制技艺",
        "举办日期": date,
        "举办场地": "市民俗馆",
        "观展人数": "0",
        "媒体报道": "待定",
        "展演状态": "筹备中",
        "备注说明": "改期稿交接场景",
    })
    assert not missing, f"缺少必填字段: {missing}"
    return entry


def _media_drafts_for(exhibition_id: int) -> list[dict]:
    return [
        row for row in store.rows("media_coverage")
        if row.get("关联展演ID") == exhibition_id
    ]


class TestRescheduleHandover:
    """改期稿交接主流程：回执失效 → 交接给新稿经手人。"""

    def test_01_approve_creates_linked_draft(self):
        """展演 12-10 方案获批后，自动生成的报道草稿绑定本次方案。"""
        svc = service_for("exhibition")
        exhibition = _create_exhibition("元宵灯彩展演", OLD_DATE)
        self.__class__.exhibition_id = exhibition["id"]

        entry, msg = svc.run_action(exhibition["id"], "审批展演")
        assert entry is not None and entry["status"] == "已批准", msg

        drafts = _media_drafts_for(exhibition["id"])
        assert len(drafts) == 1, "获批后应生成一份报道草稿"
        draft = drafts[0]
        assert draft["方案日期"] == OLD_DATE
        assert draft["status"] == "草稿"
        self.__class__.old_draft_id = draft["id"]

    def test_02_editor_registers_minutes(self):
        """编辑为 12-10 旧稿登记采访纪要并领用稿件。"""
        svc = service_for("media_coverage")
        entry, msg, _ = svc.run_action_with_flows(
            self.old_draft_id, "登记纪要",
            {"纪要内容": "采访灯彩老艺人：扎制工序与传承谱系", "采编编辑": "王编辑"},
        )
        assert entry is not None, msg
        minutes = entry["采访纪要"]
        assert minutes["状态"] == "在办"
        assert minutes["对应方案日期"] == OLD_DATE
        assert entry["领用回执"]["状态"] == "有效"
        assert entry["领用回执"]["经手人"] == "王编辑"

    def test_03_adjust_plan_back_to_pending(self):
        """负责人调整方案改期到 12-17 并指定新稿经手人：状态回退待审批，旧回执作废。"""
        svc = service_for("exhibition")
        entry, msg = svc.run_action(
            self.exhibition_id, "调整方案",
            {"举办日期": NEW_DATE, "新稿经手人": "李编辑", "备注说明": "因场地原因改期"},
        )
        assert entry is not None, msg
        assert entry["status"] == "待审批", "调整方案后应回退待审批"
        assert entry["举办日期"] == NEW_DATE

        old_draft = store.find("media_coverage", self.old_draft_id)
        receipt = old_draft["领用回执"]
        assert receipt["状态"] == "已失效", "指定新稿经手人后旧回执应作废"

    def test_04_old_draft_cannot_be_accepted_before_reapproval(self):
        """重新审批之前，旧稿不能作为新方案收录；纪要和原日期仍可从旧稿查回。"""
        svc = service_for("media_coverage")
        entry, msg, _ = svc.run_action_with_flows(self.old_draft_id, "审核收录")
        assert entry is None, "未重新审批前收录应被拒绝"
        assert "尚未获批" in msg

        old_draft = store.find("media_coverage", self.old_draft_id)
        assert old_draft["status"] == "草稿"
        assert old_draft["采访纪要"]["内容"] == "采访灯彩老艺人：扎制工序与传承谱系"
        assert old_draft["方案日期"] == OLD_DATE, "原活动日期仍可从旧稿凭据查回"

    def test_05_reapproval_creates_new_plan_draft(self):
        """12-17 方案获批后生成新方案稿件，旧稿仍对应旧方案。"""
        svc = service_for("exhibition")
        entry, msg = svc.run_action(self.exhibition_id, "审批展演")
        assert entry is not None and entry["status"] == "已批准", msg

        drafts = _media_drafts_for(self.exhibition_id)
        by_date = {d["方案日期"]: d for d in drafts}
        assert OLD_DATE in by_date and NEW_DATE in by_date, "应同时存在新旧两版稿件"
        assert by_date[NEW_DATE]["经手人"] == "李编辑", "新稿应由指定的新稿经手人接手"
        self.__class__.new_draft_id = by_date[NEW_DATE]["id"]

    def test_06_old_draft_still_not_acceptable_after_reapproval(self):
        """获批后旧稿仍对应旧方案日期，持旧稿号收录仍被拒绝。"""
        svc = service_for("media_coverage")
        entry, msg, _ = svc.run_action_with_flows(self.old_draft_id, "审核收录")
        assert entry is None, "旧方案稿件不应直接收录"
        assert "改期稿交接" in msg

    def test_07_handover_to_new_handler(self):
        """旧稿回执已失效：纪要当场交接给获准接手的新稿经手人。"""
        svc = service_for("media_coverage")
        entry, msg, _ = svc.run_action_with_flows(self.old_draft_id, "改期稿交接")
        assert entry is not None, msg

        old_draft = store.find("media_coverage", self.old_draft_id)
        new_draft = store.find("media_coverage", self.new_draft_id)
        # 新稿获得纪要，经手人为新稿经手人
        assert new_draft["采访纪要"]["内容"] == "采访灯彩老艺人：扎制工序与传承谱系"
        assert new_draft["采访纪要"]["状态"] == "在办"
        assert new_draft["采访纪要"]["原方案日期"] == OLD_DATE
        assert new_draft["经手人"] == "李编辑"
        assert new_draft["领用回执"]["状态"] == "有效"
        # 旧稿纪要保留可查，仅标记已交接
        assert old_draft["采访纪要"]["状态"] == "已交接"
        assert old_draft["采访纪要"]["内容"] == "采访灯彩老艺人：扎制工序与传承谱系"
        assert old_draft["方案日期"] == OLD_DATE
        assert old_draft["交接记录"], "旧稿应留有交接记录"

    def test_08_accept_binds_current_plan_and_keeps_history(self):
        """收录新方案稿件时绑定本次已审批方案，旧稿记录不被覆盖。"""
        svc = service_for("media_coverage")
        entry, msg, _ = svc.run_action_with_flows(self.new_draft_id, "审核收录")
        assert entry is not None, msg
        assert entry["status"] == "已收录"
        assert entry["收录凭据"]["方案日期"] == NEW_DATE
        assert entry["收录凭据"]["展演ID"] == self.exhibition_id
        assert [h["方案日期"] for h in entry["收录历史"]] == [NEW_DATE]

        old_draft = store.find("media_coverage", self.old_draft_id)
        assert old_draft.get("收录历史", []) == [], "旧稿收录历史不应被新日期覆盖"
        assert old_draft["方案日期"] == OLD_DATE


class TestContinueEditingBranch:
    """续编分支：未指定新稿经手人，原编辑续编，纪要并入重新审批后的那版稿。"""

    def test_continue_editing_handover(self):
        ex_svc = service_for("exhibition")
        media_svc = service_for("media_coverage")

        exhibition = _create_exhibition("端午龙舟技艺展演", OLD_DATE)
        ex_svc.run_action(exhibition["id"], "审批展演")
        old_draft = _media_drafts_for(exhibition["id"])[0]

        # 原编辑登记纪要并先把旧方案稿收录（形成原日期的收录历史）
        entry, msg, _ = media_svc.run_action_with_flows(
            old_draft["id"], "登记纪要",
            {"纪要内容": "采访龙舟制作匠人：选材与雕刻", "采编编辑": "王编辑"},
        )
        assert entry is not None, msg
        entry, msg, _ = media_svc.run_action_with_flows(old_draft["id"], "审核收录")
        assert entry is not None and entry["status"] == "已收录", msg
        assert [h["方案日期"] for h in entry["收录历史"]] == [OLD_DATE]

        # 调整方案但不指定新稿经手人 → 回执保持有效（仍由他续编）
        entry, msg = ex_svc.run_action(
            exhibition["id"], "调整方案", {"举办日期": NEW_DATE})
        assert entry is not None and entry["status"] == "待审批", msg
        assert old_draft["领用回执"]["状态"] == "有效", "未指定新经手人时回执应保持有效"

        # 重新审批后，原编辑也只能把纪要纳入重新审批后的那版稿
        ex_svc.run_action(exhibition["id"], "审批展演")
        drafts = {d["方案日期"]: d for d in _media_drafts_for(exhibition["id"])}
        new_draft = drafts[NEW_DATE]

        entry, msg, _ = media_svc.run_action_with_flows(old_draft["id"], "审核收录")
        assert entry is None and "改期稿交接" in msg

        entry, msg, _ = media_svc.run_action_with_flows(old_draft["id"], "改期稿交接")
        assert entry is not None, msg
        assert "续编" in msg
        assert new_draft["采访纪要"]["内容"] == "采访龙舟制作匠人：选材与雕刻"
        assert new_draft["经手人"] == "王编辑", "续编时经手人仍为原编辑"

        # 新日期收录后，原日期的已收录历史不被覆盖
        entry, msg, _ = media_svc.run_action_with_flows(new_draft["id"], "审核收录")
        assert entry is not None and entry["status"] == "已收录", msg
        assert [h["方案日期"] for h in new_draft["收录历史"]] == [NEW_DATE]
        assert [h["方案日期"] for h in old_draft["收录历史"]] == [OLD_DATE], (
            "原日期的已收录历史应保留在旧稿上"
        )


class TestSameNameExhibitionIsolation:
    """同名展演：两场的稿件和纪要按展演各自归属。"""

    def test_same_name_exhibitions_keep_drafts_separate(self):
        ex_svc = service_for("exhibition")
        media_svc = service_for("media_coverage")

        # 第一场同名展演
        first = _create_exhibition("中秋灯彩同名展演", "2026-12-20")
        ex_svc.run_action(first["id"], "审批展演")
        first_draft = _media_drafts_for(first["id"])[0]
        entry, msg, _ = media_svc.run_action_with_flows(
            first_draft["id"], "登记纪要",
            {"纪要内容": "第一场采访：灯彩扎制老匠人", "采编编辑": "王编辑"},
        )
        assert entry is not None, msg

        # 第二场同名展演，附一份别的采访
        second = _create_exhibition("中秋灯彩同名展演", "2027-01-05")
        ex_svc.run_action(second["id"], "审批展演")
        second_draft = _media_drafts_for(second["id"])[0]
        entry, msg, _ = media_svc.run_action_with_flows(
            second_draft["id"], "登记纪要",
            {"纪要内容": "第二场采访：青年灯彩学员", "采编编辑": "赵编辑"},
        )
        assert entry is not None, msg

        # 验收：两场的稿件和纪要各自归属，互不相混
        assert first_draft["id"] != second_draft["id"]
        assert first_draft["关联展演ID"] == first["id"]
        assert second_draft["关联展演ID"] == second["id"]
        assert first_draft["采访纪要"]["内容"] == "第一场采访：灯彩扎制老匠人"
        assert second_draft["采访纪要"]["内容"] == "第二场采访：青年灯彩学员"
        assert first_draft["采访纪要"]["登记编辑"] == "王编辑"
        assert second_draft["采访纪要"]["登记编辑"] == "赵编辑"
        assert first_draft["方案日期"] == "2026-12-20"
        assert second_draft["方案日期"] == "2027-01-05"

        # 各自按现行方案收录，互不影响
        entry, msg, _ = media_svc.run_action_with_flows(first_draft["id"], "审核收录")
        assert entry is not None and entry["收录凭据"]["展演ID"] == first["id"], msg
        entry, msg, _ = media_svc.run_action_with_flows(second_draft["id"], "审核收录")
        assert entry is not None and entry["收录凭据"]["展演ID"] == second["id"], msg


class TestHandoverGuards:
    """改期稿交接与纪要登记的约束。"""

    def test_handover_requires_minutes(self):
        media_svc = service_for("media_coverage")
        ex_svc = service_for("exhibition")
        exhibition = _create_exhibition("无纪要展演", "2026-12-21")
        ex_svc.run_action(exhibition["id"], "审批展演")
        draft = _media_drafts_for(exhibition["id"])[0]
        entry, msg, _ = media_svc.run_action_with_flows(draft["id"], "改期稿交接")
        assert entry is None and "没有在办采访纪要" in msg

    def test_register_minutes_requires_content_and_editor(self):
        media_svc = service_for("media_coverage")
        ex_svc = service_for("exhibition")
        exhibition = _create_exhibition("缺信息展演", "2026-12-22")
        ex_svc.run_action(exhibition["id"], "审批展演")
        draft = _media_drafts_for(exhibition["id"])[0]
        entry, msg, _ = media_svc.run_action_with_flows(
            draft["id"], "登记纪要", {"纪要内容": "", "采编编辑": "王编辑"})
        assert entry is None and "纪要内容" in msg
        entry, msg, _ = media_svc.run_action_with_flows(
            draft["id"], "登记纪要", {"纪要内容": "采访要点", "采编编辑": ""})
        assert entry is None and "采编编辑" in msg

    def test_reapproval_does_not_duplicate_draft(self):
        """同一方案日期重复审批不重复建稿。"""
        ex_svc = service_for("exhibition")
        exhibition = _create_exhibition("重复审批展演", "2026-12-23")
        ex_svc.run_action(exhibition["id"], "审批展演")
        ex_svc.run_action(exhibition["id"], "调整方案", {"举办日期": "2026-12-23"})
        # 状态未变化时调整方案不触发联动；再次审批同日期方案
        entry, msg = ex_svc.run_action(exhibition["id"], "审批展演")
        assert entry is not None, msg
        drafts = _media_drafts_for(exhibition["id"])
        assert len(drafts) == 1, "同一方案日期只应有一份稿件"
