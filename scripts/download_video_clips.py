import argparse
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote


DATA = Path(__file__).resolve().parents[1] / "data"
BASE = "https://huggingface.co/datasets/lmms-lab/EgoLife/resolve"
LEVEL_ONE_CLIP = "DAY1_A1_JAKE_11230000"


def validate(path, clip):
    if path.stat().st_size != clip["bytes"]:
        raise ValueError(f"Unexpected file size: {path}")
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    if checksum != clip["sha256"]:
        raise ValueError(f"SHA-256 mismatch: {path}")


def download(clip, revision):
    final = DATA / "raw" / f"{clip['clip_id']}.mp4"
    partial = final.with_suffix(".mp4.part")
    if not final.exists():
        for attempt in range(3):
            if partial.exists() and partial.stat().st_size >= clip["bytes"]:
                break
            url = f"{BASE}/{revision}/{quote(clip['repository_path'])}"
            result = subprocess.run(
                ["curl", "--fail", "--silent", "--show-error", "--location",
                 "--continue-at", "-", "--connect-timeout", "20", "--max-time", "300",
                 "--output", str(partial), url],
                check=False,
            )
            if result.returncode == 0:
                break
            if result.returncode not in {6, 7, 18, 28, 52, 55, 56, 92} or attempt == 2:
                result.check_returncode()
        validate(partial, clip)
        partial.rename(final)
    validate(final, clip)
    print(f"Verified {final.name} ({clip['bytes']} bytes)", flush=True)


if __name__ == "__main__":
    benchmark = DATA / "benchmark"
    revision = json.loads((benchmark / "video_manifest.json").read_bytes())["revision"]
    mapping = json.loads((benchmark / "timestamp_mapping.json").read_bytes())["video_clips"]
    parser = argparse.ArgumentParser(description="Resume and verify selected original EgoLife clips.")
    parser.add_argument("scope", choices=["level1", *mapping, "all"])
    parser.add_argument("--list", action="store_true", help="Print planned size without downloading.")
    parser.add_argument("--jobs", type=int, choices=range(1, 13), default=1, metavar="1–12")
    args = parser.parse_args()
    selected = mapping[args.scope] if args.scope in mapping else [
        clip for video in mapping.values() for clip in video
        if args.scope == "all" or clip["clip_id"] == LEVEL_ONE_CLIP
    ]
    if args.list:
        print(f"{len(selected)} clips, {sum(clip['bytes'] for clip in selected)} bytes")
    else:
        (DATA / "raw").mkdir(exist_ok=True)
        failed = []
        with ThreadPoolExecutor(max_workers=args.jobs) as executor:
            jobs = {executor.submit(download, clip, revision): clip["clip_id"] for clip in selected}
            for job in as_completed(jobs):
                try:
                    job.result()
                except (ValueError, OSError, subprocess.CalledProcessError) as exc:
                    failed.append(jobs[job])
                    print(f"Failed {jobs[job]}: {exc}", flush=True)
        if failed:
            parser.exit(1, f"Retry required for {len(failed)} clips. Partial files were retained.\n")
