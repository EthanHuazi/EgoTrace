# EgoTrace

EgoTrace is a web application for building personal spatial memory from egocentric video. Upload a recording, ask questions in natural language, and jump to the moments that support an answer.

## Features

- Build searchable memories from video frames and audio transcripts.
- Retrieve evidence with text and visual embeddings.
- Review timestamped evidence in the video player and revisit previous answers.

## Getting started

The Docker Compose setup uses an AMD64 CPU backend. It supports Apple Silicon through Docker Desktop. Alibaba Cloud Model Studio provides model inference and embeddings, and iFlytek provides speech transcription. [Backend build guide](docs/amd64_build.md) · [Provider setup](docs/bailian_adapter.md)

1. Copy `configs/remote.env.example` to `.env` in the repository root and fill in your API credentials.
2. Build the AMD64 base backend image using the [backend build guide](docs/amd64_build.md).
3. Run the following commands from the repository root.

```bash
docker build --platform linux/amd64 -f configs/backend.bailian.Dockerfile \
  -t lightmem-ego-backend-amd64:812e83c-bailian LightMem-Ego-main
docker build -f LightMem-Ego-main/docker/frontend.Dockerfile \
  -t lightmem-ego-frontend:latest LightMem-Ego-main

cd LightMem-Ego-main
docker compose -p lightmem-ego-bailian --env-file ../.env \
  -f compose.yaml -f ../configs/compose.mac.yaml \
  -f ../configs/compose.apt-mirror.yaml -f ../configs/compose.bailian.yaml \
  -f ../configs/compose.level1.yaml up --no-build -d --wait \
  backend-api backend-workers frontend
```

Once the services are running, open the web app, upload a video, and wait for its memory to be ready before asking a question. [Open EgoTrace](http://127.0.0.1:8080/history-demo/)

## Upstream project

EgoTrace builds on the LightMem-Ego web workflow. The adapted source in `LightMem-Ego-main/` is based on upstream commit `812e83c781f06e1b354ca1d6612c2acab9d10dd2` and retains its license and copyright notices. [LightMem-Ego](https://github.com/zjunlp/LightMem-Ego) · [Upstream license](LightMem-Ego-main/LICENSE)
