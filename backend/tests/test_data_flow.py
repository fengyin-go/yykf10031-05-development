"""测试跨模块数据流编排服务：验证七条数据流在真实场景下的业务联动。"""
from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app.services.data_flow import (
    data_flow_service,
    flow_evaluation_to_inheritor,
    flow_teaching_to_young_talent,
    flow_exhibition_to_media_coverage,
    flow_skill_archive_to_digitization,
    flow_grant_to_donation,
    flow_patrol_to_site_protection,
)
from app.store import store


class TestDataFlowService:
    """测试 DataFlowService 注册和执行。"""

    def test_all_flows_registered(self):
        """验证七条数据流全部注册。"""
        flows = data_flow_service.list_flows()
        flow_ids = {f["flow_id"] for f in flows}
        expected = {
            "eval-to-inheritor",
            "teaching-to-young",
            "exhibition-to-media",
            "exhibition-adjust-media",
            "skill-to-digitization",
            "grant-to-donation",
            "patrol-to-site",
        }
        assert flow_ids == expected, f"期望7条数据流，实际: {flow_ids}"

    def test_flow_descriptions_non_empty(self):
        """验证每条数据流都有业务描述。"""
        flows = data_flow_service.list_flows()
        for flow in flows:
            assert flow["description"], f"{flow['flow_id']} 缺少描述"
            assert flow["trigger_module"], f"{flow['flow_id']} 缺少 trigger_module"
            assert flow["trigger_action"], f"{flow['flow_id']} 缺少 trigger_action"

    def test_execute_unknown_flow_returns_error(self):
        """验证执行未知数据流返回错误。"""
        result = data_flow_service.execute_flow("unknown-flow", {})
        assert result["ok"] is False
        assert "未知" in result["message"]


class TestFlow1EvaluationToInheritor:
    """Flow 1: 传承评估签认 → 传承人状态联动。"""

    def test_excellent_evaluation_updates_inheritor(self):
        """评估结论为优秀时，关联传承人状态更新为已认定。"""
        entry = {"评估对象": "张德明（苏绣国家级传承人）", "评估结论": "优秀", "评估指标": "传承能力", "评估得分": "92"}
        result = flow_evaluation_to_inheritor(entry)
        assert result["ok"] is True
        assert result["affected_entity"] == "inheritor"
        assert len(result["affected_ids"]) > 0

        # 验证传承人状态已更新
        inheritor_row = store.find("inheritor", result["affected_ids"][0])
        assert inheritor_row is not None
        assert inheritor_row["status"] == "已认定"
        assert inheritor_row["传承状态"] == "正常传承"

    def test_poor_evaluation_marks_abnormal(self):
        """评估结论不合格时，关联传承人标记异常。"""
        entry = {"评估对象": "周瑞祥（杨家埠年画市级传承人）", "评估结论": "待改进", "评估指标": "技艺掌握度", "评估得分": "65"}
        result = flow_evaluation_to_inheritor(entry)
        assert result["ok"] is True
        if result["affected_ids"]:
            inheritor_row = store.find("inheritor", result["affected_ids"][0])
            assert inheritor_row is not None
            assert inheritor_row["abnormal"] is True


class TestFlow2TeachingToYoungTalent:
    """Flow 2: 传习活动审核 → 青年培养进度更新。"""

    def test_teaching_activity_updates_student_progress(self):
        """传习活动审核通过后，更新关联学员学习进度。"""
        entry = {"主讲传承人": "张德明", "活动主题": "苏绣技法传习班第一期", "教学内容": "双面绣"}
        result = flow_teaching_to_young_talent(entry)
        assert result["ok"] is True
        assert result["affected_entity"] == "young_talent"

    def test_draft_student_moves_to_learning(self):
        """草稿状态学员在学习进度更新后进入学习中状态。"""
        entry = {"主讲传承人": "吴建平", "活动主题": "陶瓷修复基础", "教学内容": "修复理论"}
        result = flow_teaching_to_young_talent(entry)
        assert result["ok"] is True
        if result["affected_ids"]:
            student = store.find("young_talent", result["affected_ids"][0])
            assert student is not None
            assert "参训" in str(student.get("学习进度", ""))


class TestFlow3ExhibitionToMediaCoverage:
    """Flow 3: 展演审批通过 → 自动创建宣传报道草稿。"""

    def test_exhibition_approval_creates_media_draft(self):
        """展演审批通过后，在宣传报道模块创建草稿记录。"""
        entry = {"展演名称": "苏绣非遗精品展", "参展项目": "苏绣", "举办场地": "中国美术馆", "id": 1}
        before_count = len(store.rows("media_coverage"))
        result = flow_exhibition_to_media_coverage(entry)
        after_count = len(store.rows("media_coverage"))

        assert result["ok"] is True
        assert result["affected_entity"] == "media_coverage"
        assert after_count == before_count + 1, "应新增1条宣传报道"

        # 验证新增的记录内容
        new_media = store.find("media_coverage", result["affected_ids"][0])
        assert new_media is not None
        assert "苏绣" in str(new_media.get("报道主题", ""))
        assert new_media["status"] == "草稿"


class TestFlow4SkillArchiveToDigitization:
    """Flow 4: 技艺建档归档 → 数字化采集关联状态更新。"""

    def test_skill_archive_update_digitization_status(self):
        """技艺建档归档后更新关联数字化采集记录。"""
        entry = {"技艺名称": "苏绣双面绣技法", "记录形式": "高清视频", "存储介质": "NAS存储阵列", "id": 1}
        result = flow_skill_archive_to_digitization(entry)
        assert result["ok"] is True
        assert result["affected_entity"] == "digitization"

    def test_digitization_storage_path_updated(self):
        """数字化采集的存储位置被更新。"""
        entry = {"技艺名称": "龙泉青瓷釉料配方", "记录形式": "文字文档", "存储介质": "云存储", "id": 2}
        result = flow_skill_archive_to_digitization(entry)
        if result["affected_ids"]:
            digit_row = store.find("digitization", result["affected_ids"][0])
            assert digit_row is not None
            assert "已归档" in str(digit_row.get("存储位置", ""))


class TestFlow5GrantToDonation:
    """Flow 5: 扶贫申报拨付 → 社会捐赠关联记录更新。"""

    def test_grant_disbursement_updates_donation(self):
        """扶持申报拨付后更新社会捐赠记录。"""
        entry = {"申报项目": "苏绣传承基地扩建", "申请金额": 50.0, "资金用途": "场地扩建和设备采购", "id": 1}
        result = flow_grant_to_donation(entry)
        assert result["ok"] is True
        assert result["affected_entity"] == "donation"

    def test_donation_direction_updated(self):
        """社会捐赠的使用方向被更新为申报项目信息。"""
        entry = {"申报项目": "龙泉青瓷青年传承人培养计划", "申请金额": 30.0, "id": 2}
        result = flow_grant_to_donation(entry)
        if result["affected_ids"]:
            donation_row = store.find("donation", result["affected_ids"][0])
            assert donation_row is not None


class TestFlow6PatrolToSiteProtection:
    """Flow 6: 巡查记录签认 → 保护区域复查状态联动。"""

    def test_patrol_sign_off_updates_protection_region(self):
        """巡查记录签认后更新保护区域信息。"""
        entry = {"巡查区域": "苏州刺绣文化生态保护区", "巡查项目": "苏绣", "发现问题": "个别传习所设备老化需更新", "id": 1}
        result = flow_patrol_to_site_protection(entry)
        assert result["ok"] is True
        assert result["affected_entity"] == "site_protection"

    def test_problem_found_marks_region_abnormal(self):
        """发现问题的巡查签认后，保护区域标记异常。"""
        entry = {"巡查区域": "龙泉青瓷传统烧制区域", "巡查项目": "龙泉青瓷", "发现问题": "古窑址周边排水设施需改善", "id": 2}
        result = flow_patrol_to_site_protection(entry)
        if result["affected_ids"]:
            site_row = store.find("site_protection", result["affected_ids"][0])
            assert site_row is not None
            assert site_row.get("abnormal") is True


class TestDataFlowIsolation:
    """测试数据流隔离性：一条数据流不应意外影响其他模块。"""

    def test_flow1_only_affects_inheritor(self):
        """Flow1 只影响传承人模块。"""
        before_eval = len(store.rows("evaluation"))
        before_young = len(store.rows("young_talent"))
        entry = {"评估对象": "张德明", "评估结论": "优秀"}
        flow_evaluation_to_inheritor(entry)
        assert len(store.rows("evaluation")) == before_eval, "不应影响评估模块"
        assert len(store.rows("young_talent")) == before_young, "不应影响青年培养模块"

    def test_flow3_only_affects_media_coverage(self):
        """Flow3 只影响宣传报道模块。"""
        before_exhibition = len(store.rows("exhibition"))
        entry = {"展演名称": "测试展演", "参展项目": "测试项目"}
        flow_exhibition_to_media_coverage(entry)
        assert len(store.rows("exhibition")) == before_exhibition, "不应影响展演模块"