"""Summarize the Web benchmark from saved receipts, raw rankings, and usage."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import re
from statistics import mean, median

from run_level3 import RUN, read, save


def duration(start, end):
    if not start or not end:
        return None
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def chat_rates(model, count):
    if model == "qwen-plus":
        if count <= 128_000:
            return "0.8", "2", "0.16"
        if count <= 256_000:
            return "2.4", "20", "0.48"
        return "4.8", "48", "0.96"
    if model == "qwen3-vl-plus":
        if count <= 32_000:
            return "1", "10", "0.2"
        if count <= 128_000:
            return "1.5", "15", "0.3"
        return "3", "30", "0.6"
    if model in {"text-embedding-v4", "tongyi-embedding-vision-plus-2026-03-06"}:
        return "0.5", "0", "0.5"
    raise ValueError(f"No recorded public price for {model}")


def usage(path):
    result = {
        "requests": 0, "success": 0, "missing_usage": 0, "input_tokens": 0,
        "output_tokens": 0, "cached_tokens": 0, "public_price_cny": None,
    }
    if not path.exists():
        return result
    total = Decimal(0)
    by_model = defaultdict(Counter)
    unknown_models = set()
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        result["requests"] += 1
        model = row["model"]
        current = by_model[model]
        current["requests"] += 1
        if not 200 <= (row.get("http_status") or 0) < 300:
            current[f"HTTP {row.get('http_status')}"] += 1
            continue
        result["success"] += 1
        current["success"] += 1
        data = row.get("usage") or {}
        supplied_input = data.get("prompt_tokens", data.get("input_tokens", data.get("total_tokens")))
        if supplied_input is None:
            result["missing_usage"] += 1
            current["missing_usage"] += 1
            continue
        n_in = int(supplied_input)
        n_out = int(data.get("completion_tokens", data.get("output_tokens", 0)))
        n_cached = int((data.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        for k, v in [("input_tokens", n_in), ("output_tokens", n_out), ("cached_tokens", n_cached)]:
            result[k] += v
            current[k] += v
        try:
            input_rate, output_rate, cache_rate = map(Decimal, chat_rates(model, n_in))
        except ValueError:
            unknown_models.add(model)
            continue
        total += ((n_in - n_cached) * input_rate + n_out * output_rate + n_cached * cache_rate) / 1_000_000
    result["public_price_cny"] = str(total)
    result["partial_price"] = bool(result["missing_usage"] or unknown_models)
    result["by_model"] = by_model
    if unknown_models:
        result["unknown_models"] = sorted(unknown_models)
    return result


def original_ranking(result):
    memory = result.get("memory_results") or {}
    text_only = result.get("retrieval_mode") == "text_only"
    source = "text_results" if text_only else "fused_results"
    records = memory.get(source)
    if not isinstance(records, list) or not records:
        return []
    ranking = []
    for rank, record in enumerate(records, start=1):
        if text_only and record.get("retrieval_rank") != rank:
            return []
        segment = str(record.get("canonical_segment_id") or record.get("segment_id") or "")
        match = re.search(r"seg_(\d{6})_(\d{6})$", segment)
        if not match:
            return []
        start, end = (int(value) * 1000 for value in match.groups())
        ranking.append({
            "rank": rank, "segment_id": segment, "start_ms": start,
            "end_ms": end, "score": record.get("score") if text_only else record.get("fused_score"),
            "ranking_source": "memory_results." + source,
        })
    return ranking


def hit_in_top(ranking, expected, k):
    if len(ranking) < k:
        return None
    return any(max(r["start_ms"], e["start_ms"]) < min(r["end_ms"], e["end_ms"])
               for r in ranking[:k] for e in expected)


def evaluate(question, folder, judgment):
    path = folder / "result.json"
    output = {k: question[k] for k in (
        "question_id", "video_id", "category", "question", "ground_truth",
        "verification_status", "evidence_intervals",
    )}
    output.update(status="unexecuted", correctness=None, error_analysis=None)
    if not path.exists():
        return output
    doc = read(path)
    result = doc.get("result") or {}
    ranking = original_ranking(result)
    output.update(
        status=doc["status"], task_id=doc.get("task_id"),
        model_answer=result.get("answer"),
        ranked_retrieved_evidence=ranking, returned_timestamps=result.get("timestamps"),
        wall_seconds=duration(doc.get("created_at"), doc.get("updated_at")),
        worker_seconds=duration(doc.get("claimed_at"), doc.get("updated_at")),
        processing_ms=(result.get("latency") or {}).get("total_ms"),
        recall_at_1=hit_in_top(ranking, question["evidence_intervals"], 1),
        recall_at_5=hit_in_top(ranking, question["evidence_intervals"], 5),
        retrieval_mode=result.get("retrieval_mode"), generation_status=result.get("generation_status"),
        provider_usage=usage(folder / "usage.jsonl"),
    )
    if doc["status"] in {"failed", "error", "aborted", "cancelled", "canceled"} or not result.get("answer"):
        output.update(correctness=0, error_analysis=result.get("message") or "No answer from Web endpoint")
    elif judgment is not None:
        output.update(correctness=judgment["correctness"], error_analysis=judgment["error_analysis"])
    return output


def rate(values):
    measured = [v for v in values if v is not None]
    return {"hits": sum(measured), "eligible": len(measured),
            "rate": None if not measured else sum(measured) / len(measured)}


def numeric(values):
    measured = [v for v in values if v is not None]
    return {"count": len(measured), "mean": mean(measured) if measured else None,
            "median": median(measured) if measured else None}


def group(rows):
    return {
        "questions": len(rows), "executed": sum(r["status"] != "unexecuted" for r in rows),
        "accuracy": rate(r["correctness"] for r in rows),
        "recall_at_1": rate(r.get("recall_at_1") for r in rows),
        "recall_at_5": rate(r.get("recall_at_5") for r in rows),
        "wall_seconds": numeric(r.get("wall_seconds") for r in rows),
        "processing_ms": numeric(r.get("processing_ms") for r in rows),
        "statuses": Counter(r["status"] for r in rows),
    }


def main():
    judgments_file = RUN / "judgments.json"
    judgments = read(judgments_file) if judgments_file.exists() else {}
    questions = read(RUN / "questions-frozen.json")
    review_path = RUN / "audio-review-confirmation.json"
    reviewed_ids = set(read(review_path)["confirmed_question_ids"]) if review_path.exists() else set()
    pending_ids = {q["question_id"] for q in questions if q["verification_status"] == "needs_human_audio_review"}
    if not reviewed_ids <= pending_ids:
        raise ValueError("Audio review contains IDs outside the frozen pending-audio set")
    rows = [evaluate(q, RUN / q["video_id"] / q["question_id"], judgments.get(q["question_id"])) for q in questions]
    for row in rows:
        row["verification_status_at_run"] = row["verification_status"]
        if row["question_id"] in reviewed_ids:
            row["verification_status"] = "verified_human_audio"
    videos = {}
    for v in read(RUN / "plan.json"):
        folder = RUN / v["video_id"]
        statusfile = folder / "build.json"
        if not statusfile.exists():
            continue
        build = read(statusfile)
        videos[v["video_id"]] = {
            "session_id": build["session_id"], "status": build["status"], "stage": build["stage"],
            "query_ready": build["query_ready"], "original_bytes": v["bytes"],
            "finished_build_wall_seconds": duration(build.get("created_at"), build.get("updated_at"))
            if build["status"] in {"ready", "failed"} else None,
            "storage_after_qa": read(folder / "storage-after-qa.json") if (folder / "storage-after-qa.json").exists() else None,
            "provider_usage": usage(folder / "build-usage.jsonl"),
            "asr": read(folder / "asr.json") if (folder / "asr.json").exists() else None,
        }
    after = RUN / "provider-after.jsonl"
    before = (RUN / "provider-before.jsonl").read_bytes()
    if after.exists():
        ledger_bytes = after.read_bytes()
        assert ledger_bytes.startswith(before)
        (RUN / "provider-delta.jsonl").write_bytes(ledger_bytes[len(before):])
    result = {
        "assessment_status": "final" if reviewed_ids == pending_ids and all(r["correctness"] is not None for r in rows) else "provisional",
        "overall": group(rows),
        "visually_verified": group([r for r in rows if r["verification_status"] == "verified_video"]),
        "human_audio_verified": group([r for r in rows if r["verification_status"] == "verified_human_audio"]),
        "pending_audio_review": group([r for r in rows if r["verification_status"] == "needs_human_audio_review"]),
        "categories": {cat: group([r for r in rows if r["category"] == cat]) for cat in sorted({r["category"] for r in rows})},
        "videos": videos, "total_provider_usage": usage(RUN / "provider-delta.jsonl"),
    }
    save(RUN / "metrics.json", result)
    save(RUN / "results.json", rows)
    fields = sorted(set().union(*(row.keys() for row in rows)))
    with (RUN / "results.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in row.items()})
    print(json.dumps({k: result[k] for k in ("assessment_status", "overall", "total_provider_usage")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
