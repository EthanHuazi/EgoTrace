"""Offline protocol checks. The fixture responses are not model output."""

import asyncio
import json
import os
import pickle
from pathlib import Path
from tempfile import mkdtemp
from unittest import TestCase, main
from unittest.mock import patch

import httpx
import numpy as np
import openai
from pydantic import BaseModel

from em2mem.embedding import EmbeddingModel
from em2mem.embedding.bailian import BailianVisualEmbeddingModel, TEXT_MODEL, VISUAL_MODEL
from em2mem.llm import LLMModel
from online_memory.build_em2mem_memory import _build_visual_embeddings
from online_visual.visual_index import load_visual_index, save_visual_index
from online_visual.vlm2vec_runtime import get_global_vlm2vec_runtime


CHAT_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
LLM_NAME = "qwen3.5-plus-2026-04-20"


class Answer(BaseModel):
    answer: str


class EmbeddingResponse:
    status_code = 200

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


class BailianProtocolTest(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            "OPENAI_API_KEY": "offline-protocol-fixture",
            "OPENAI_BASE_URL": CHAT_URL,
            "EM2MEM_OPENAI_FORCE_CHAT_COMPLETIONS": "0",
            "EM2MEM_TEXT_EMBED_BACKEND": "bailian",
            "EM2MEM_TEXT_EMBED_MODEL": TEXT_MODEL,
            "EM2MEM_VISUAL_BACKEND": "bailian",
            "EM2MEM_VIS_EMBED_MODEL": VISUAL_MODEL,
        })
        env.start()
        self.addCleanup(env.stop)
        self.requests = []

    def test_text_batch_matches_input_index(self):
        def reply(url, json, headers, timeout, allow_redirects):
            self.assertEqual(url, CHAT_URL + "/embeddings")
            self.assertEqual(headers["Authorization"], "Bearer offline-protocol-fixture")
            self.assertFalse(allow_redirects)
            self.assertEqual(json["model"], TEXT_MODEL)
            self.assertEqual(json["dimensions"], 1024)
            self.assertEqual(json["encoding_format"], "float")
            self.requests.append(len(json["input"]))
            rows = [{"index": i, "embedding": [int(text)] * 1024}
                    for i, text in enumerate(json["input"])]
            return EmbeddingResponse({"data": list(reversed(rows))})

        with patch("requests.post", side_effect=reply):
            matrix = EmbeddingModel().encode_text([str(i) for i in range(12)], batch_size=99)
        self.assertEqual(self.requests, [10, 2])
        self.assertEqual(matrix.dtype, np.float32)
        np.testing.assert_array_equal(matrix[:, 0], np.arange(12))

    def test_visual_frame_clip_and_query_share_model_and_index(self):
        def reply(url, json, **_):
            self.assertTrue(url.endswith("/multimodal-embedding/multimodal-embedding"))
            self.assertEqual(json["model"], VISUAL_MODEL)
            self.assertEqual(json["parameters"]["dimension"], 1152)
            inputs = json["input"]["contents"]
            self.requests.append(inputs)
            vector = [1.0] + [0.0] * 1151
            return EmbeddingResponse({"output": {"embeddings": [
                {"index": i, "embedding": vector} for i in range(len(inputs))]}})

        session = Path("/fixtures")
        path = Path(mkdtemp()) / "clip_embeddings.pkl"
        with patch("requests.post", side_effect=reply):
            self.assertTrue(_build_visual_embeddings(session, [{"video_path": "sample.mp4"}], path))
            with path.open("rb") as stream:
                saved = pickle.load(stream)
            query = EmbeddingModel().encode_vis_query("Where is it?")
            self.assertEqual(query.shape, (1, 1152))
            frames = self.requests[0][0]["multi_images"]
            self.assertEqual(len(frames), 16)
            self.assertTrue(all(frame.startswith("data:image/jpeg;base64,") for frame in frames))
            self.assertEqual(self.requests[1], [{"text": "Where is it?"}])
            vector_index = path.parent / "visual.index"
            save_visual_index(vector_index, np.stack([saved["sample.mp4"]]))
            scores, rows = load_visual_index(vector_index).search(query, 1)
            self.assertEqual(int(rows[0][0]), 0)
            self.assertAlmostEqual(float(scores[0][0]), 1)
            runtime = get_global_vlm2vec_runtime(backend="bailian", model_path=VISUAL_MODEL)
            from PIL import Image
            self.assertEqual(runtime.encode_images([Image.new("RGB", (16, 16))]).shape, (1, 1152))
            self.assertEqual(runtime.encode_texts(["query"]).shape, (1, 1152))

    def test_bad_embeddings_fail_without_retry_or_fallback(self):
        with patch("requests.post", return_value=EmbeddingResponse({
            "output": {"embeddings": [{"index": 0, "embedding": [1]}]},
        })) as post:
            with self.assertRaisesRegex(ValueError, "dimension"):
                BailianVisualEmbeddingModel().encode_text("query")
            post.assert_called_once()

    def test_chat_uses_sdk_for_structured_streaming_and_async(self):
        model = LLMModel(LLM_NAME, cache_dir=mkdtemp())
        self.assertEqual(model.provider, "openai")
        self.assertEqual(model.model.sync_client.max_retries, 0)

        def reply(request):
            self.assertTrue(str(request.url).endswith("/chat/completions"))
            body = json.loads(request.content)
            self.assertEqual(body["model"], LLM_NAME)
            self.assertIs(body["enable_thinking"], False)
            self.assertNotIn("reasoning_effort", body)
            self.requests.append(body)
            if body.get("stream"):
                chunk = {"id": "fixture", "object": "chat.completion.chunk", "created": 0,
                         "model": LLM_NAME, "choices": [{"index": 0, "delta": {"content": "stub stream"},
                                                          "finish_reason": "stop"}]}
                return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                      text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")
            return httpx.Response(200, json={"id": "fixture", "object": "chat.completion", "created": 0,
                "model": LLM_NAME, "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": '{"answer":"stub"}'}}]})

        transport = httpx.MockTransport(reply)
        model.model.sync_client.close()
        asyncio.run(model.model.async_client.close())
        model.model.sync_client = openai.OpenAI(api_key="fixture", base_url=CHAT_URL,
                                               http_client=httpx.Client(transport=transport))
        model.model.async_client = openai.AsyncOpenAI(api_key="fixture", base_url=CHAT_URL,
                                                     http_client=httpx.AsyncClient(transport=transport))
        self.assertEqual(model.generate("structured fixture", text_format=Answer).answer, "stub")
        self.assertEqual(self.requests[0]["response_format"], {"type": "json_object"})
        self.assertIn("JSON", self.requests[0]["messages"][-1]["content"])
        self.assertEqual(model.stream_generate("stream fixture"), "stub stream")
        result = asyncio.run(model.model._generate_single_prompt("async fixture", text_format=Answer))
        self.assertEqual(result.answer, "stub")
        self.assertEqual(len(self.requests), 3)


if __name__ == "__main__":
    main(verbosity=2)
