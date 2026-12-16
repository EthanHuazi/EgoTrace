"""Translate the existing embedding interfaces to Bailian's HTTPS APIs."""

import base64
import io
import math
import os
from threading import Lock
from time import sleep

import numpy as np
import requests
from PIL import Image

from online_llm_config import bailian_api_key
from online_provider_usage import record_bailian

TEXT_MODEL = "text-embedding-v4"
VISUAL_MODEL = "tongyi-embedding-vision-plus-2026-03-06"
VISUAL_PATH = "/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding"
_REQUEST_LOCK = Lock()


def text_endpoint() -> str:
    base = (os.getenv("OPENAI_BASE_URL") or "").rstrip("/")
    if not base:
        raise RuntimeError("Set OPENAI_BASE_URL to the Bailian compatible endpoint")
    return f"{base}/embeddings"


def _post(endpoint: str, payload: dict) -> dict:
    if not endpoint.startswith("https://"):
        raise ValueError("Bailian embeddings require an HTTPS endpoint")
    headers = {"Authorization": f"Bearer {bailian_api_key()}"}
    timeout = float(os.getenv("EM2MEM_BAILIAN_EMBED_TIMEOUT_SECONDS", "60"))
    retry_connection = os.getenv("EM2MEM_BAILIAN_RETRY_EMBED_CONNECTION", "0") == "1"
    attempts = 2 if retry_connection else 1
    for attempt in range(attempts):
        try:
            with _REQUEST_LOCK:
                response = requests.post(endpoint, json=payload, headers=headers,
                                         timeout=(10, timeout), allow_redirects=False)
            break
        except requests.RequestException as exc:
            record_bailian(payload["model"], "embedding", status=0)
            if attempt + 1 == attempts or not isinstance(exc, requests.ConnectionError):
                raise RuntimeError(f"Bailian embedding request failed ({type(exc).__name__})") from None
            sleep(1)
    if response.status_code != 200:
        record_bailian(payload["model"], "embedding", status=response.status_code)
        raise RuntimeError(f"Bailian embedding request failed with HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError:
        raise RuntimeError("Bailian embedding response is not JSON") from None
    if not isinstance(data, dict) or data.get("code"):
        raise RuntimeError("Bailian embedding service returned an error payload")
    operation = "text_embedding" if payload["model"] == TEXT_MODEL else "visual_embedding"
    if operation == "visual_embedding":
        modality = next(iter(payload["input"]["contents"][0]))
        operation = f"{operation}:{modality}"
    record_bailian(payload["model"], operation, data)
    return data


def _ordered_vectors(rows: object, count: int, dimension: int, normalize: bool = False) -> np.ndarray:
    if not isinstance(rows, list) or len(rows) != count:
        raise ValueError("Bailian embedding result count does not match input")
    ordered = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("index")) is not int:
            raise ValueError("Bailian embedding result has an invalid index")
        ordered[row["index"]] = row.get("embedding")
    if set(ordered) != set(range(count)):
        raise ValueError("Bailian embedding result has missing or duplicate indexes")
    result = np.asarray([ordered[index] for index in range(count)], dtype=np.float32)
    if result.shape != (count, dimension) or not np.isfinite(result).all():
        raise ValueError("Bailian embedding result has an invalid dimension or value")
    if normalize:
        result /= np.maximum(np.linalg.norm(result, axis=1, keepdims=True), 1e-12)
    return result


class BailianTextEmbeddingModel:
    model_name = TEXT_MODEL
    dimension = 1024

    def __init__(self):
        self.remote_url = text_endpoint()
        self.normalize = os.getenv("EM2MEM_TEXT_EMBED_NORMALIZE", "0").lower() in {"1", "true", "yes"}

    def encode_text(self, texts, batch_size: int | None = None, **_) -> np.ndarray:
        texts = [texts] if isinstance(texts, str) else list(texts)
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        limit = min(10, max(1, batch_size or 10))
        batches = []
        for start in range(0, len(texts), limit):
            batch = texts[start:start + limit]
            data = _post(self.remote_url, {
                "model": self.model_name, "input": batch,
                "dimensions": self.dimension, "encoding_format": "float",
            })
            batches.append(_ordered_vectors(data.get("data"), len(batch), self.dimension, self.normalize))
        return np.concatenate(batches)

    encode = encode_text


def _jpeg_data(image: Image.Image) -> str:
    with io.BytesIO() as output:
        image.convert("RGB").save(output, format="JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def _video_images(path, nframes: int, max_pixels: int) -> list[str]:
    from decord import VideoReader, cpu

    reader = VideoReader(str(path), ctx=cpu(0), num_threads=1)
    if not len(reader) or not 1 <= nframes <= 16 or max_pixels < 1:
        raise ValueError("Invalid clip or Bailian frame sampling parameters")
    # Match the original uniformly spaced sampling, including both endpoints.
    indexes = np.rint(np.linspace(0, len(reader) - 1, min(nframes, len(reader)))).astype(int).tolist()
    contents = []
    for frame in reader.get_batch(indexes).asnumpy():
        image = Image.fromarray(frame)
        scale = min(1.0, math.sqrt(max_pixels / (image.width * image.height)))
        if scale < 1.0:
            image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))),
                                 Image.Resampling.BICUBIC)
        contents.append(_jpeg_data(image))
    return contents


class BailianVisualEmbeddingModel:
    model_name = VISUAL_MODEL
    dimension = 1152

    def __init__(self, normalize: bool = True):
        self.normalize = normalize
        origin = (os.getenv("OPENAI_BASE_URL") or "").rstrip("/").removesuffix("/compatible-mode/v1")
        self.remote_url = os.getenv("EM2MEM_BAILIAN_VISUAL_URL") or f"{origin or 'https://dashscope.aliyuncs.com'}{VISUAL_PATH}"

    def _embed(self, contents: list[dict]) -> np.ndarray:
        data = _post(self.remote_url, {
            "model": self.model_name, "input": {"contents": contents},
            "parameters": {"dimension": self.dimension},
        })
        output = data.get("output")
        return _ordered_vectors(output.get("embeddings") if isinstance(output, dict) else None,
                                len(contents), self.dimension, self.normalize)

    def _encode_items(self, contents: list[dict], batch_size: int) -> np.ndarray:
        if not contents:
            return np.empty((0, self.dimension), dtype=np.float32)
        limit = min(8, max(1, batch_size))
        return np.concatenate([self._embed(contents[start:start + limit])
                               for start in range(0, len(contents), limit)])

    def encode_text(self, texts, batch_size: int = 8, **_) -> np.ndarray:
        texts = [texts] if isinstance(texts, str) else texts
        return self._encode_items([{"text": text} for text in texts], batch_size)

    def encode_image(self, images, batch_size: int = 8, **_) -> np.ndarray:
        from os import PathLike

        if isinstance(images, (str, PathLike, Image.Image)):
            images = [images]
        contents = []
        for image in images:
            if isinstance(image, Image.Image):
                encoded = _jpeg_data(image)
            else:
                with Image.open(image) as file:
                    encoded = _jpeg_data(file)
            contents.append({"image": encoded})
        return self._encode_items(contents, batch_size)

    def encode_video(self, paths, num_frames: int = 16, max_pixels: int = 360 * 420,
                     nframes: int | None = None, **_) -> np.ndarray:
        from os import PathLike

        paths = [paths] if isinstance(paths, (str, PathLike)) else list(paths)
        if not paths:
            return np.empty((0, self.dimension), dtype=np.float32)
        result = []
        for path in paths:
            images = _video_images(path, nframes if nframes is not None else num_frames, max_pixels)
            result.append(self._embed([{"multi_images": images}]))
        return np.concatenate(result)
