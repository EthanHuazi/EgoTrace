import csv
import json
import re
from collections import Counter
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / "data"
WINDOWS = [
    ("11:22:00", "11:30:00", "整理箱子、放笔、讨论邀请名单"),
    ("11:33:00", "11:42:00", "搬纸箱、摆放花束、讨论手工活动"),
    ("12:27:00", "12:37:00", "共同拼图、借还充电器、操作手机"),
    ("13:13:00", "13:21:00", "安装架子、移动白板、讨论部件"),
    ("13:34:00", "13:44:00", "处理板子、报午饭选项、摆放厨房电器"),
]
CATEGORIES = ("Object Finding", "Conversation Recall", "Life Summary")
QA_PATH = "EgoLifeQA/EgoLifeQA_A1_JAKE.json"


def milliseconds(timestamp):
    hours, minutes, seconds = timestamp.replace(",", ".").split(":")
    whole, _, fraction = seconds.partition(".")
    return ((int(hours) * 60 + int(minutes)) * 60 + int(whole)) * 1000 + int(fraction.ljust(3, "0"))


def clock_ms(clip_id):
    hhmmssff = clip_id.rsplit("_", 1)[-1]
    if hhmmssff[-2:] != "00":
        return None
    return milliseconds(f"{hhmmssff[:2]}:{hhmmssff[2:4]}:{hhmmssff[4:6]}")


def annotation(kind, hour):
    return f"EgoLifeCap/{kind}/A1_JAKE/DAY1/A1_JAKE_DAY1_{hour}000000.srt"


def cues_for(path):
    hour = int(Path(path).stem.rsplit("_", 1)[-1][:2]) * 3_600_000
    data = (DATA / "annotations" / path).read_text(encoding="utf-8-sig")
    result = {}
    for block in re.split(r"\n\s*\n", data.strip()):
        number, timing, *_ = block.splitlines()
        start, end = timing.split(" --> ")
        result[int(number)] = (hour + milliseconds(start), hour + milliseconds(end))
    return result


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    metadata = DATA / "metadata"
    revision = json.loads((metadata / "hf_dataset.json").read_bytes())["sha"]
    files = json.loads((metadata / "day1_video_tree.json").read_bytes())
    clips_by_start = {}
    for file in files:
        clip_id = Path(file["path"]).stem
        start = clock_ms(clip_id)
        if start is not None:
            clips_by_start[start] = (clip_id, file)

    manifest = []
    mapping = {}
    for index, (start_time, end_time, topic) in enumerate(WINDOWS, 1):
        video_id = f"video_{index:02}"
        start = milliseconds(start_time)
        end = milliseconds(end_time)
        clips = []
        for clip_start in range(start, end, 30_000):
            clip_id, file = clips_by_start[clip_start]
            clips.append({"clip_id": clip_id, "repository_path": file["path"],
                          "bytes": file["size"], "sha256": file["lfs"]["oid"],
                          "day_start_ms": clip_start, "day_end_ms": clip_start + 30_000,
                          "video_start_ms": clip_start - start, "video_end_ms": clip_start + 30_000 - start})
        manifest.append({"video_id": video_id, "day_start": start_time, "day_end": end_time,
                         "planned_duration_seconds": (end - start) // 1000,
                         "planned_bytes": sum(clip["bytes"] for clip in clips),
                         "original_clip_ids": [clip["clip_id"] for clip in clips],
                         "annotation_topics": topic, "status": "planned"})
        mapping[video_id] = clips

    output = DATA / "benchmark"
    output.mkdir(exist_ok=True)
    questions = []
    srt_cache = {}
    qa = {str(row["ID"]): row for row in json.loads((DATA / "annotations" / QA_PATH).read_bytes())}
    source_rows = (DATA / "question_drafts.txt").read_text(encoding="utf-8").splitlines()
    for row in source_rows:
        if not row or row.startswith("#"):
            continue
        video, category, question, truth, references, qa_id = row.split("|")
        video_id = f"video_{int(video):02}"
        evidence = []
        sources = []
        original_clip_ids = set()
        video_clips = mapping[video_id]
        video_start = video_clips[0]["day_start_ms"]
        for reference in references.split():
            kind, hour, cue = reference[0], reference[1:3], int(reference[4:])
            path = annotation({"D": "DenseCaption", "T": "Transcript"}[kind], hour)
            if path not in srt_cache:
                srt_cache[path] = cues_for(path)
            start, end = srt_cache[path][cue]
            if not video_start <= start < end <= video_clips[-1]["day_end_ms"]:
                raise ValueError(f"Evidence outside {video_id}: {reference}")
            evidence.append({"start_ms": start - video_start, "end_ms": end - video_start})
            sources.append({"path": path, "srt_cue": cue})
            original_clip_ids.update(clip["clip_id"] for clip in video_clips
                                     if start < clip["day_end_ms"] and end > clip["day_start_ms"])
        if qa_id:
            record = qa[qa_id]
            if record["target_time"]["date"] != "DAY1":
                raise ValueError(f"Question {qa_id} requires evidence from another day")
            sources.append({"path": QA_PATH, "official_question_id": qa_id})
            if question == "<official>":
                question = record["question_chinese"]
                truth = record[f"choice_{record['answer'].lower()}_chinese"]
                source_type = "official"
            else:
                source_type = "adapted_official"
        else:
            source_type = "annotation_derived"
        questions.append({"question_id": f"Q{len(questions) + 1:02}", "video_id": video_id,
                          "category": CATEGORIES[int(category) - 1], "question": question,
                          "ground_truth": truth, "evidence_intervals": sorted(evidence, key=lambda x: x["start_ms"]),
                          "original_clip_ids": sorted(original_clip_ids), "source_type": source_type,
                          "source_reference": sources, "verification_status": "needs_video_audio_review"})

    counts = Counter((q["video_id"], q["category"]) for q in questions)
    if counts != {(video_id, category): 2 for video_id in mapping for category in CATEGORIES}:
        raise ValueError(f"Unexpected question distribution: {counts}")
    write_json(output / "video_manifest.json", {"revision": revision, "videos": manifest})
    write_json(output / "timestamp_mapping.json", {"status": "nominal_from_filenames_unverified",
                                                   "time_unit": "ms", "video_clips": mapping})
    write_json(output / "test_questions.json", questions)
    with (output / "test_questions.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(questions[0]))
        writer.writeheader()
        for row in questions:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v
                             for k, v in row.items()})


if __name__ == "__main__":
    main()
