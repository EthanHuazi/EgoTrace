"""Run the frozen benchmark through the same local Web routes as the history page."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "results/level3"
BASE = "http://127.0.0.1:8080/api"
CONTAINER = "lightmem-ego-bailian-backend-api-1"
LEDGER = "/app/backend/logs/level1-provider-usage.jsonl"
TERMINAL = {"done", "completed", "success", "ok", "failed", "error", "aborted", "cancelled", "canceled", "not_found"}
RETRYABLE_BUILD_ERRORS = (
    "Event descriptions failed for", "Bailian embedding request failed (ConnectionError)",
    "Bailian embedding request failed with HTTP 429", "Bailian embedding request failed with HTTP 50",
)


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, doc):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


def read(path):
    return json.loads(path.read_text())


def log(message):
    line = f"{now()} {message}"
    print(line, flush=True)
    with (RUN / "timeline.log").open("a") as output:
        output.write(line + "\n")


def api(route, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"} if data is not None else {}
    with urlopen(Request(BASE + route, data=data, headers=headers), timeout=30) as res:
        return json.load(res)


def ledger():
    return subprocess.check_output(["docker", "exec", CONTAINER, "cat", LEDGER])


def write_usage(path, before):
    after = ledger()
    if not after.startswith(before):
        raise RuntimeError("The provider ledger changed before the saved byte offset")
    path.write_bytes(after[len(before):])


def upload(video, folder):
    ident = video["upload_id"]
    route = f"/video-uploads/{ident}"
    try:
        return api(route)
    except HTTPError as exc:
        if exc.code != 404:
            raise
    if (folder / "upload.json").exists():
        raise RuntimeError("Existing upload receipt disappeared from the Web service")
    command = [
        "curl", "--silent", "--show-error", "--fail-with-body", "--max-time", "290",
        "-F", f"upload_id={ident}", "-F", f"video=@{ROOT / video['path']};type=video/mp4",
        BASE + "/video-uploads",
    ]
    response = json.loads(subprocess.check_output(command))
    save(folder / "upload.json", response)
    return response


def poll(route, path, terminal, timeout, label, interval):
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        try:
            current = api(route)
        except (URLError, TimeoutError):
            time.sleep(interval)
            continue
        save(path, current)
        state = (current["status"], current.get("stage"))
        if state != previous:
            log(f"{label} {state[0]} {state[1] or ''}")
            previous = state
        if current["status"] in terminal:
            return current
        time.sleep(interval)
    raise TimeoutError(f"{label} did not reach a terminal state")


def snapshot_storage(session, folder, phase):
    path = "/app/backend/online_sessions/" + session
    output = subprocess.check_output(["docker", "exec", CONTAINER, "du", "-sk", path], text=True)
    save(folder / f"storage-{phase}.json", {"disk_usage_kib": int(output.split()[0])})


def build(video, folder, initial, resume_failed):
    upload_id = video["upload_id"]
    route = f"/video-uploads/{upload_id}"
    before_path = folder / "build-usage-before.jsonl"
    if not before_path.exists():
        if initial:
            before_path.write_bytes((RUN / "provider-before.jsonl").read_bytes())
        else:
            before_path.write_bytes(ledger())
    response = upload(video, folder)
    if response["status"] == "failed" and resume_failed:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        save(folder / f"previous-failure-{stamp}.json", response)
        response = api(route + "/resume", {})
        save(folder / "resume.json", response)
    status = poll(route, folder / "build.json", {"ready", "failed"}, 4800, video["video_id"], 7)
    if not (folder / "build-usage.jsonl").exists() or resume_failed:
        write_usage(folder / "build-usage.jsonl", before_path.read_bytes())
    snapshot_storage(status["session_id"], folder, "build")
    if status["status"] != "ready" or not status.get("query_ready"):
        log(f"{video['video_id']} build error: {status.get('error')}")
        return False
    return True


def ask(question, video, folder):
    qid = question["question_id"]
    session = "video_" + video["upload_id"]
    folder.mkdir(exist_ok=True)
    final = folder / "result.json"
    usage_before = folder / "usage-before.jsonl"
    if final.exists():
        if not (folder / "usage.jsonl").exists():
            write_usage(folder / "usage.jsonl", usage_before.read_bytes())
        return
    receipt = folder / "accepted.json"
    if receipt.exists():
        accepted = read(receipt)
    else:
        payload = {
            "question": question["question"], "mode": "async", "response_mode": "legacy",
            "memory_mode": "auto", "cache_mode": "off", "use_image_evidence": True,
            "max_image_frames": 6, "max_image_evidence": 6, "answer_tts": False,
            "client_source": "history_demo", "input_method": "text",
        }
        if (folder / "submission-started.json").exists():
            raise RuntimeError(f"{qid} has an unresolved submission. Verify Web history before retrying.")
        usage_before.write_bytes(ledger())
        save(folder / "request.json", payload)
        save(folder / "submission-started.json", {"at": now()})
        accepted = api(f"/session/{session}/ask", payload)
        save(receipt, accepted)
    task = accepted["task_id"]
    route = f"/query_task/{task}"
    status = poll(route + "?compact=1", folder / "status.json", TERMINAL, 1100, qid, 2)
    result = api(route)
    assert result.get("session_id", session) == session
    assert (result.get("result") or {}).get("session_id", session) == session
    if result["status"] != status["status"]:
        raise RuntimeError(f"{qid} terminal status differs between full and compact responses")
    save(final, result)
    write_usage(folder / "usage.jsonl", usage_before.read_bytes())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", choices=[f"video_{i:02d}" for i in range(1, 6)])
    parser.add_argument("--resume-failed", action="store_true", help="Resume a failed build using its previous upload ID.")
    parser.add_argument("--recover-transient", action="store_true", help="Retry a recoverable build at most twice per run.")
    args = parser.parse_args()
    if args.resume_failed and not args.video:
        parser.error("--resume-failed requires --video")
    questions = read(RUN / "questions-frozen.json")
    plan = read(RUN / "plan.json")
    with (RUN / "run.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for index, video in enumerate(plan):
            vid = video["video_id"]
            if args.video and vid != args.video:
                continue
            folder = RUN / vid
            folder.mkdir(exist_ok=True)
            already_built = (folder / "build.json").exists() and read(folder / "build.json")["status"] == "ready"
            if not already_built:
                succeeded = build(video, folder, index == 0, args.resume_failed)
                for _ in range(2 if args.recover_transient else 0):
                    if succeeded or not str(read(folder / "build.json").get("error")).startswith(RETRYABLE_BUILD_ERRORS):
                        break
                    succeeded = build(video, folder, index == 0, True)
                if not succeeded:
                    (RUN / "provider-after.jsonl").write_bytes(ledger())
                    return 1
            for question in questions:
                if question["video_id"] == vid:
                    ask(question, video, folder / question["question_id"])
            snapshot_storage("video_" + video["upload_id"], folder, "after-qa")
            (RUN / "provider-after.jsonl").write_bytes(ledger())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
