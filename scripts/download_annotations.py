import concurrent.futures
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1] / "data"
DATASET = "https://huggingface.co/datasets/lmms-lab/EgoLife"
PREFIXES = (
    "EgoLifeCap/DenseCaption/A1_JAKE/DAY1/",
    "EgoLifeCap/Transcript/A1_JAKE/DAY1/",
)
QA_FILE = "EgoLifeQA/EgoLifeQA_A1_JAKE.json"


def download(path, revision):
    url = f"{DATASET}/resolve/{revision}/{quote(path)}"
    target = ROOT / "annotations" / path
    if target.exists():
        payload = target.read_bytes()
    else:
        with urlopen(url, timeout=30) as response:
            payload = response.read(2_000_001)
        if len(payload) > 2_000_000:
            raise ValueError(f"Annotation exceeds download limit: {path}")
    if path.endswith(".json"):
        json.loads(payload)
    elif "-->" not in payload.decode("utf-8-sig"):
        raise ValueError(f"Invalid SRT annotation: {path}")
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = target.with_suffix(".part")
        staging.write_bytes(payload)
        staging.replace(target)
    return {"path": path, "url": url, "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest()}


if __name__ == "__main__":
    metadata = json.loads((ROOT / "metadata/hf_dataset.json").read_bytes())
    paths = sorted(entry["rfilename"] for entry in metadata["siblings"]
                   if entry["rfilename"] == QA_FILE
                   or (entry["rfilename"].startswith(PREFIXES)
                       and entry["rfilename"].endswith(".srt")))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda path: download(path, metadata["sha"]), paths))
    (ROOT / "metadata/annotation_manifest.json").write_text(
        json.dumps(records, indent=2) + "\n", encoding="utf-8")
    print(f"{len(records)} annotation files, {sum(item['bytes'] for item in records)} bytes")
