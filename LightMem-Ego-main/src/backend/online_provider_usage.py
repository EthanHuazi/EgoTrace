"""Optional provider-usage ledger without credentials or request content."""

import json
import logging
import os
from datetime import datetime, timezone

_TOKEN_FIELDS = {
    "prompt_tokens", "completion_tokens", "input_tokens", "output_tokens", "total_tokens",
    "cached_tokens", "reasoning_tokens", "text_tokens", "image_tokens", "video_tokens", "audio_tokens",
}


def _read(obj, key):
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def record_bailian(model, operation, response=None, *, status=None):
    path = os.getenv("EM2MEM_PROVIDER_USAGE_LOG")
    if not path:
        return
    usage = _read(response, "usage")
    numbers = {key: value for key in _TOKEN_FIELDS if type(value := _read(usage, key)) is int}
    for field in ("prompt_tokens_details", "completion_tokens_details", "input_tokens_details"):
        details = _read(usage, field)
        selected = {key: value for key in _TOKEN_FIELDS if type(value := _read(details, key)) is int}
        if selected:
            numbers[field] = selected
    row = {
        "ts": datetime.now(timezone.utc).isoformat(), "provider": "bailian",
        "model": model, "operation": operation, "http_status": status if status is not None else 200,
        "request_id": (_read(response, "request_id") or _read(response, "_request_id") or _read(response, "id")),
        "usage": numbers,
    }
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except OSError:
        logging.getLogger(__name__).exception("Could not write the provider usage ledger")
