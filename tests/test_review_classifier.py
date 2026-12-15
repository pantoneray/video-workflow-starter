import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import review_classifier as rc


class ReviewClassifierTests(unittest.TestCase):
    def make_item(self, item_id, text, version="v1", remote_submitted=False):
        return {
            "item_id": item_id,
            "version": version,
            "text": text,
            "text_sha256": rc.sha_text(text),
            "remote_submitted": remote_submitted,
        }

    def test_splits_approved_title_rework_body_rework_and_deferred_independently(self):
        items = {
            "task_id": "batch-demo",
            "items": [
                self.make_item("01", "原文一", remote_submitted=False),
                self.make_item("02", "原文二", remote_submitted="proof-2"),
                self.make_item("03", "原文三（正文通过，仅标题改）"),
                self.make_item("04", "原文四（正文待改）"),
                self.make_item("05", "原文五（暂缓）"),
                self.make_item("06", "原文六（拒绝）"),
            ],
        }
        decisions = [
            {
                "item_id": "01",
                "version": "v1",
                "text_sha256": rc.sha_text("原文一"),
                "body_decision": "approved",
                "title_decision": "approved",
                "selected_title_option": "A",
                "comment": "通过",
                "source_ref": "notion:anchor-01",
            },
            {
                "item_id": "02",
                "version": "v1",
                "text_sha256": rc.sha_text("原文二"),
                "body_decision": "approved",
                "comment": "已交过",
                "source_ref": "notion:anchor-02",
            },
            {
                "item_id": "03",
                "version": "v1",
                "text_sha256": rc.sha_text("原文三（正文通过，仅标题改）"),
                "body_decision": "approved",
                "title_decision": "rework",
                "hook_decision": "rework",
                "title_feedback": "标题太普通，请换一个具体生活场景提问",
                "comment": "正文通过，标题修改",
                "source_ref": "notion:anchor-03",
            },
            {
                "item_id": "04",
                "version": "v1",
                "text_sha256": rc.sha_text("原文四（正文待改）"),
                "body_decision": "rework",
                "comment": "请补开头指代对象",
            },
            {
                "item_id": "05",
                "version": "v1",
                "text_sha256": rc.sha_text("原文五（暂缓）"),
                "body_decision": "deferred",
                "comment": "先留到下一批",
            },
            {
                "item_id": "06",
                "version": "v1",
                "text_sha256": rc.sha_text("原文六（拒绝）"),
                "body_decision": "rejected",
                "comment": "主题不合",
            },
        ]
        out = rc.classify(items, decisions)
        self.assertEqual(out["remote_actions_performed"], 0)
        self.assertFalse(out["payment_or_upload_authorized"])
        # 01 and 03 both enter approved_ready_for_preflight without waiting for 04 or title rework
        self.assertEqual([x["item_id"] for x in out["approved_ready_for_preflight"]], ["01", "03"])
        self.assertEqual([x["item_id"] for x in out["approved_existing_remote_check_first"]], ["02"])
        self.assertEqual([x["item_id"] for x in out["title_or_hook_rework_only"]], ["03"])
        self.assertTrue(out["title_or_hook_rework_only"][0]["body_approved_preserved"])
        self.assertEqual([x["item_id"] for x in out["rework_for_next_review"]], ["04"])
        self.assertEqual([x["item_id"] for x in out["deferred"]], ["05"])
        self.assertEqual([x["item_id"] for x in out["rejected"]], ["06"])

    def test_rejects_read_complete_checkbox_and_hash_tampering(self):
        items = [self.make_item("01", "原文一")]
        with self.assertRaisesRegex(ValueError, "read_complete_checkbox"):
            rc.classify(
                items,
                [
                    {
                        "item_id": "01",
                        "version": "v1",
                        "text_sha256": rc.sha_text("原文一"),
                        "body_decision": "approved",
                        "only_mark_read": True,
                        "comment": "看完了",
                    }
                ],
            )
        with self.assertRaisesRegex(ValueError, "decision_text_hash_mismatch"):
            rc.classify(
                items,
                [
                    {
                        "item_id": "01",
                        "version": "v1",
                        "text_sha256": "0" * 64,
                        "body_decision": "approved",
                        "comment": "通过",
                    }
                ],
            )


if __name__ == "__main__":
    unittest.main()
