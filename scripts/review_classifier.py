#!/usr/bin/env python3
"""Read-only batch classifier splitting approved, title/hook rework, and body rework branches."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

VALID_DECISIONS = {"approved", "rework", "deferred", "rejected", "pending"}
VALID_PART_DECISIONS = {"approved", "rework", "pending"}
VALID_TITLE_OPTIONS = {"A", "B", "custom"}


def sha_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def parse_items_payload(data):
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data.get("task_id"), data["items"]
    if isinstance(data, list):
        return None, data
    raise ValueError("items_payload_invalid")


def parse_decisions_payload(data):
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        return data["items"]
    if isinstance(data, list):
        return data
    raise ValueError("decisions_payload_invalid")


def item_text_and_hash(row):
    text = row.get("translation", row.get("text", row.get("original_exact")))
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"missing_item_text:{row.get('item_id')}")
    expected_hash = row.get("translation_sha256", row.get("text_sha256"))
    actual_hash = sha_text(text)
    if expected_hash != actual_hash:
        raise ValueError(f"item_text_hash_mismatch:{row.get('item_id')}")
    return text, actual_hash


def item_version(row):
    version = row.get("version", row.get("copy_version"))
    if not isinstance(version, str) or not version.strip():
        raise ValueError(f"missing_item_version:{row.get('item_id')}")
    return version


def classify(items_payload, decisions_payload):
    task_id, raw_items = parse_items_payload(items_payload)
    raw_decisions = parse_decisions_payload(decisions_payload)
    items_by_id = {}
    for row in raw_items:
        item_id = row.get("item_id")
        if not isinstance(item_id, str) or not item_id.strip():
            raise ValueError("missing_item_id")
        if item_id in items_by_id:
            raise ValueError(f"duplicate_item:{item_id}")
        _, digest = item_text_and_hash(row)
        version = item_version(row)
        items_by_id[item_id] = {
            "row": row,
            "version": version,
            "text_sha256": digest,
            "remote_submitted": bool(row.get("remote_submitted")),
            "remote_id": row.get("remote_id") or (row.get("remote_submitted") if isinstance(row.get("remote_submitted"), str) else None),
        }

    decisions_by_id = {}
    for dec in raw_decisions:
        item_id = dec.get("item_id")
        if not isinstance(item_id, str) or item_id not in items_by_id:
            raise ValueError(f"unknown_decision_item:{item_id}")
        if item_id in decisions_by_id:
            raise ValueError(f"duplicate_review_decision:{item_id}")
        if dec.get("only_mark_read") is True or dec.get("decision_basis") == "read_complete_only":
            raise ValueError(f"read_complete_checkbox_cannot_decide:{item_id}")
        body_decision = dec.get("body_decision", dec.get("decision"))
        if body_decision not in VALID_DECISIONS:
            raise ValueError(f"unknown_review_decision:{item_id}")
        title_decision = dec.get("title_decision")
        if title_decision is not None and title_decision not in VALID_PART_DECISIONS:
            raise ValueError(f"unknown_title_decision:{item_id}")
        hook_decision = dec.get("hook_decision")
        if hook_decision is not None and hook_decision not in VALID_PART_DECISIONS:
            raise ValueError(f"unknown_hook_decision:{item_id}")
        option = dec.get("selected_title_option")
        if option is not None and option not in VALID_TITLE_OPTIONS:
            raise ValueError(f"unknown_title_option:{item_id}")
        item = items_by_id[item_id]
        dec_version = dec.get("version", dec.get("revision"))
        if dec_version != item["version"]:
            raise ValueError(f"decision_version_mismatch:{item_id}")
        dec_hash = dec.get("text_sha256", dec.get("translation_sha256"))
        if dec_hash != item["text_sha256"]:
            raise ValueError(f"decision_text_hash_mismatch:{item_id}")
        decisions_by_id[item_id] = dec

    ready_preflight = []
    existing_remote = []
    title_or_hook_rework = []
    body_rework = []
    deferred = []
    rejected = []
    pending = []

    for item_id, item in items_by_id.items():
        dec = decisions_by_id.get(item_id)
        if dec is None:
            pending.append({"item_id": item_id, "version": item["version"], "reason": "decision_missing"})
            continue
        body_decision = dec.get("body_decision", dec.get("decision"))
        comment = str(dec.get("comment") or "").strip()
        source_ref = str(dec.get("source_ref") or "").strip()
        if body_decision == "approved":
            if not comment and not source_ref:
                raise ValueError(f"approval_source_or_comment_missing:{item_id}")
            title_decision = dec.get("title_decision", "approved")
            hook_decision = dec.get("hook_decision", "approved")
            selected_option = dec.get("selected_title_option")
            entry = {
                "item_id": item_id,
                "version": item["version"],
                "text_sha256": item["text_sha256"],
                "title_decision": title_decision,
                "hook_decision": hook_decision,
                "selected_title_option": selected_option,
            }
            if selected_option == "custom" and dec.get("custom_title"):
                entry["custom_title"] = str(dec["custom_title"]).strip()
            if item["remote_submitted"]:
                entry["remote_id"] = item["remote_id"]
                entry["next"] = "reconcile_existing_remote_before_any_submit"
                existing_remote.append(entry)
            else:
                entry["next"] = "speech_timing_visual_and_authorization_preflight"
                ready_preflight.append(entry)
            if title_decision == "rework" or hook_decision == "rework":
                rework_feedback = str(dec.get("title_feedback") or dec.get("hook_feedback") or comment).strip()
                if not rework_feedback:
                    raise ValueError(f"title_or_hook_feedback_missing:{item_id}")
                title_or_hook_rework.append(
                    {
                        "item_id": item_id,
                        "version": item["version"],
                        "text_sha256": item["text_sha256"],
                        "body_approved_preserved": True,
                        "title_decision": title_decision,
                        "hook_decision": hook_decision,
                        "feedback": rework_feedback,
                        "next": "revise_title_or_hook_only_keep_body_approved",
                    }
                )
        elif body_decision == "rework":
            if not comment:
                raise ValueError(f"rework_feedback_missing:{item_id}")
            body_rework.append(
                {
                    "item_id": item_id,
                    "version": item["version"],
                    "text_sha256": item["text_sha256"],
                    "feedback": comment,
                    "next": "apply_feedback_retranslate_and_resubmit_review",
                }
            )
        elif body_decision == "deferred":
            deferred.append({"item_id": item_id, "version": item["version"], "comment": comment})
        elif body_decision == "rejected":
            rejected.append({"item_id": item_id, "version": item["version"], "comment": comment})
        else:
            pending.append({"item_id": item_id, "version": item["version"], "reason": "pending_human_review"})

    return {
        "schema": "review-next-step-classification-v2",
        "task_id": task_id,
        "total_items": len(items_by_id),
        "approved_ready_for_preflight": ready_preflight,
        "approved_existing_remote_check_first": existing_remote,
        "title_or_hook_rework_only": title_or_hook_rework,
        "rework_for_next_review": body_rework,
        "deferred": deferred,
        "rejected": rejected,
        "pending": pending,
        "remote_actions_performed": 0,
        "payment_or_upload_authorized": False,
    }


def write_atomic(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            tmp_name = tmp.name
            json.dump(payload, tmp, ensure_ascii=False, indent=2)
            tmp.write("\n")
        os.replace(tmp_name, path)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            os.unlink(tmp_name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--items", required=True)
    parser.add_argument("--decisions", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    paths = {"items": Path(args.items), "decisions": Path(args.decisions)}
    source_bytes = {name: path.read_bytes() for name, path in paths.items()}
    result = classify(json.loads(source_bytes["items"].decode("utf-8")), json.loads(source_bytes["decisions"].decode("utf-8")))
    for name, path in paths.items():
        if path.read_bytes() != source_bytes[name]:
            raise RuntimeError(f"input_changed_during_classification:{name}")
    result["input_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in source_bytes.items()}
    write_atomic(args.output, result)
    print(
        json.dumps(
            {
                "total": result["total_items"],
                "preflight": len(result["approved_ready_for_preflight"]),
                "existing_remote": len(result["approved_existing_remote_check_first"]),
                "title_or_hook_rework": len(result["title_or_hook_rework_only"]),
                "rework": len(result["rework_for_next_review"]),
                "deferred": len(result["deferred"]),
                "rejected": len(result["rejected"]),
                "pending": len(result["pending"]),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
