import argparse
import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from tempfile import mkdtemp

from download_video_clips import DATA, validate


ROOT = DATA.parent
PROCESSED = DATA / "processed"
LIMIT_BYTES = 95 * 1024 * 1024
TARGET_BYTES = 90 * 1024 * 1024
FPS = 20
AUDIO_RATE = 44100
AUDIO_BITRATE = 128_000


def tool(name):
    local = ROOT / ".tools" / name
    return str(local) if local.is_file() else name


def probe(path):
    result = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    )
    streams = json.loads(result.stdout)["streams"]
    by_type = {}
    for kind in ("video", "audio"):
        matches = [stream for stream in streams if stream["codec_type"] == kind]
        if len(matches) != 1:
            raise ValueError(f"{path.name}: expected one {kind} stream")
        by_type[kind] = matches[0]
    return by_type


def check_video(stream, duration, filename):
    codec = (stream["codec_name"], stream["pix_fmt"], stream["avg_frame_rate"])
    if codec != ("h264", "yuv420p", f"{FPS}/1"):
        raise ValueError(f"{filename}: unexpected video stream {codec}")
    if (Decimal(stream["start_time"]) != 0 or Decimal(stream["duration"]) != duration
            or int(stream["nb_frames"]) != duration * FPS):
        raise ValueError(f"{filename}: video timing or frame count differs from {duration}s at {FPS}fps")


def check_audio(stream, duration, filename):
    delta = Decimal(stream["duration"]) - duration
    if (stream["codec_name"], int(stream["sample_rate"]), stream["channels"]) != ("aac", AUDIO_RATE, 2):
        raise ValueError(f"{filename}: expected AAC stereo at {AUDIO_RATE} Hz")
    if Decimal(stream["start_time"]) != 0 or abs(delta) > Decimal("0.08"):
        raise ValueError(f"{filename}: audio timing differs from video by {delta}s")
    return delta


def ffmpeg(args, log):
    with log.open("ab") as stream:
        subprocess.run(
            [tool("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "warning", "-xerror", *args],
            check=True, stdout=subprocess.DEVNULL, stderr=stream,
        )


def source_inputs(video, clips):
    duration = Decimal(video["planned_duration_seconds"])
    files = []
    timing = []
    width_height = set()
    expected_start = clips[0]["day_start_ms"]
    for clip in clips:
        if clip["day_start_ms"] != expected_start or clip["day_end_ms"] - expected_start != 30_000:
            raise ValueError(f"Unexpected clock gap or overlap before {clip['clip_id']}")
        position = len(files) * 30_000
        if (clip["video_start_ms"], clip["video_end_ms"]) != (position, position + 30_000):
            raise ValueError(f"Unexpected output mapping for {clip['clip_id']}")
        path = DATA / "raw" / f"{clip['clip_id']}.mp4"
        validate(path, clip)
        media = probe(path)
        check_video(media["video"], Decimal(30), path.name)
        audio_delta = check_audio(media["audio"], Decimal(30), path.name)
        width_height.add((media["video"]["width"], media["video"]["height"]))
        files.append(path)
        timing.append({**clip, "probed_video_duration_ms": 30_000,
                       "probed_audio_end_ms": float((30 + audio_delta) * 1000)})
        expected_start = clip["day_end_ms"]
    if len(width_height) != 1 or duration != len(files) * 30:
        raise ValueError(f"{video['video_id']}: inconsistent source geometry or total duration")
    return files, timing, duration, width_height.pop()


def encode(paths, duration, geometry, output, log, scratch):
    concat = scratch / "video.ffconcat"
    entries = []
    for path in paths:
        quoted_path = str(path.resolve()).replace("'", "'\\''")
        entries.append(f"file '{quoted_path}'\nduration 30.000\n")
    concat.write_text("ffconcat version 1.0\n" + "".join(entries), encoding="utf-8")
    video_input = ["-f", "concat", "-safe", "0", "-i", str(concat)]
    bitrate = int(TARGET_BYTES * 8 / duration) - AUDIO_BITRATE - 20_000
    encode_video = [
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", "-threads:v", "4",
        "-b:v", str(bitrate), "-passlogfile", str(scratch / "x264"),
    ]
    ffmpeg([*video_input, "-map", "0:v:0", "-an", *encode_video,
            "-pass", "1", "-f", "null", "-"], log)

    audio_inputs = []
    audio_filters = []
    labels = []
    for index, path in enumerate(paths, 1):
        audio_inputs.extend(["-vn", "-i", str(path)])
        label = f"a{index}"
        audio_filters.append(f"[{index}:a:0]atrim=end=30,apad=whole_dur=30,asetpts=N/SR/TB[{label}]")
        labels.append(f"[{label}]")
    audio_filters.append(f"{''.join(labels)}concat=n={len(paths)}:v=0:a=1[audio]")
    ffmpeg([*video_input, *audio_inputs, "-filter_complex", ";".join(audio_filters),
            "-map", "0:v:0", "-map", "[audio]", *encode_video, "-pass", "2", "-c:a", "aac",
            "-b:a", str(AUDIO_BITRATE), "-movflags", "+faststart", "-n", str(output)], log)
    return verify_output(output, duration, geometry, log)


def verify_output(path, duration, geometry, log):
    media = probe(path)
    check_video(media["video"], duration, path.name)
    check_audio(media["audio"], duration, path.name)
    if (media["video"]["width"], media["video"]["height"]) != geometry:
        raise ValueError(f"{path.name}: output resolution differs from sources")
    if path.stat().st_size > LIMIT_BYTES:
        raise ValueError(f"{path.name}: exceeds the 95 MiB upload limit")
    ffmpeg(["-i", str(path), "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"], log)
    return {
        "video_codec": media["video"]["codec_name"],
        "frames_per_second": FPS,
        "audio_codec": media["audio"]["codec_name"],
        "audio_sample_rate_hz": AUDIO_RATE,
        "audio_channels": media["audio"]["channels"],
        "audio_duration_seconds": float(media["audio"]["duration"]),
    }


def assemble(video, clips, verify_only):
    video_id = video["video_id"]
    paths, timing, duration, geometry = source_inputs(video, clips)
    output = PROCESSED / f"{video_id}.mp4"
    log = ROOT / "evidence" / f"encode-{video_id}.log"
    if output.exists():
        media = verify_output(output, duration, geometry, log)
    elif not verify_only:
        print(f"Encoding {video_id}: {len(paths)} checked clips, {duration}s", flush=True)
        # Keep each run's pass logs and any incomplete output available for diagnosis.
        scratch = Path(mkdtemp(prefix=f".{video_id}-", dir=PROCESSED))
        staged = scratch / output.name
        media = encode(paths, duration, geometry, staged, log, scratch)
        if output.exists():
            raise FileExistsError(output)
        staged.rename(output)
    else:
        raise FileNotFoundError(output)

    with output.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"Verified {output.name}: {duration}s, {output.stat().st_size:,} bytes", flush=True)
    return {
        "video_id": video_id, "path": output.name, "duration_seconds": int(duration),
        "bytes": output.stat().st_size, "sha256": checksum, "width": geometry[0], "height": geometry[1],
        "frames": int(duration * FPS), "fully_decoded": True, **media, "clips": timing,
    }


def main():
    benchmark = DATA / "benchmark"
    plan = json.loads((benchmark / "video_manifest.json").read_bytes())
    mapping = json.loads((benchmark / "timestamp_mapping.json").read_bytes())["video_clips"]
    parser = argparse.ArgumentParser(description="Build and verify planned EgoLife MP4s.")
    parser.add_argument("scope", choices=["all", *mapping])
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=1)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    selected = [video for video in plan["videos"] if args.scope in ("all", video["video_id"])]
    PROCESSED.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        jobs = [executor.submit(assemble, video, mapping[video["video_id"]], args.verify_only)
                for video in selected]
        results = [job.result() for job in jobs]
    report = {"dataset_revision": plan["revision"], "upload_limit_bytes": LIMIT_BYTES,
              "videos": results}
    filename = "verified_manifest.json" if args.scope == "all" else f"{args.scope}.verified.json"
    (PROCESSED / filename).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
