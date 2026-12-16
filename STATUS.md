# LightMem-Ego Baseline 进度

2026-12-12，Asia/Shanghai。本文记录本科毕业设计 EgoTrace 的复现和评测过程。

## Phase 1.1 · 版本与环境

| 项目 | 验证结果 |
| --- | --- |
| 官方稳定发布 | `LightMem-Ego/` 为 `v1.0.0`，`34e2f0d1c25c04d98abb72813bf09a4b61bdf6de`。上游提交日 2026-07-14，获取日 2026-12-11。 |
| 官方 Web 部署快照 | `LightMem-Ego-main/` 为上游 `origin/main`，`812e83c781f06e1b354ca1d6612c2acab9d10dd2`。上游提交日 2026-11-23，获取日 2026-12-11。 |
| 版本选择依据 | 发布标签中有源码部署说明。包含 Docker Compose 和后续 Web 上传功能的官方默认分支另行固定，作为本地部署审查目标。两个工作树均保留。 |
| 官方结构和许可 | MIT。检查范围包括 `src/backend`、`src/frontend/online_web`、`docker`、`deploy`、Compose、环境示例和后端入口。 |
| 硬件与磁盘 | Darwin ARM64，macOS 26.7.3，Apple M5，32 GB 内存，检查时可用磁盘 577 GiB。 |
| 开发工具 | Git 2.50.1，Docker 29.8.2，Compose v5.6.0，系统 Python 3.9.6，Homebrew Python 3.12.15，Node 24.16.0，npm 11.13.0。官方镜像使用 Python 3.11、Node 22 和 Debian FFmpeg。 |
| Docker | 已启动 Docker Desktop，Docker 引擎为 Linux AArch64，虚拟机可用内存约 7.75 GiB。 |
| FFmpeg / Hugging Face | 宿主 PATH 原本缺少 `ffmpeg` / `ffprobe`。复现目录的 `.tools/` 已配置经过发行哈希核对的 ARM64 二进制，实际版本为 6.0。公开下载以固定版本 Hugging Face 接口为主。 |
| 网络 | 受限 shell 的外网 DNS 受沙箱限制。经授权的 GitHub 克隆与 Hugging Face 下载成功，Docker Hub 和 npm 的前端镜像构建成功。 |
| ARM64 | `decord==0.6.0` 在 PyPI 缺 Linux ARM64 构件，且 OpenAI 客户端包装器导入该库。官方源码工作树保持干净，使用外层 Dockerfile 构建了 AMD64 CPU 后端。禁用 GPU 模型 profile。 |

[官方 Release](https://github.com/zjunlp/LightMem-Ego/releases/tag/v1.0.0) · [官方部署文档](https://github.com/zjunlp/LightMem-Ego/blob/812e83c781f06e1b354ca1d6612c2acab9d10dd2/deploy/DOCKER.md) · [Decord 发行文件](https://pypi.org/project/decord/0.6.0/#files)

## Phase 1.2 · 纯 API 方案

已实现百炼 LLM、文本向量、视觉向量适配，沿用原版记忆、索引、检索逻辑。文本采用 `text-embedding-v4`，视觉采用支持 16 帧序列的 `tongyi-embedding-vision-plus-2026-03-06`。结构化、流式、异步、向量形状与索引已通过四项断网协议测试。讯飞沿用极速录音转写接口。真实账号鉴权、模型结果与费用待授权后验证。 [实际配置与验证](docs/bailian_adapter.md) · [早期 API 报价](docs/remote_api_plan.md)

## Phase 1.3–1.4 · 数据与题库

官方标注共 21 个文件、1,983,589 字节。清单含链接、字节数和校验哈希。A1_JAKE DAY1 官方数据目录列出 828 个 MP4。按标注内容选中 90 个文件，包含先前的 Level 1 样片。剩余 89 个已获授权下载，全部 90 个原片共 1,245,005,551 字节，均通过官方 SHA-256 校验。

已生成 5 个 MP4，时长分别为 480、540、600、480、600 秒，总计 45 分钟。文件均为 1408×1408、20 fps 的 H.264 与 44.1 kHz 双声道 AAC，大小介于 89.12–89.20 MiB。每个成片均通过 FFprobe 核验、视频与音频完整解码和 95 MiB 上限检查。30 道题均已查看证据画面，17 道通过画面核验，13 道涉及对白且已由用户人工听审确认。题干、标准答案、证据时间和原片映射已更新。 [数据说明](data/benchmark/dataset_description.md) · [成片与实测时间映射](data/processed/verified_manifest.json) · [题库 JSON](data/benchmark/test_questions.json) · [题库 CSV](data/benchmark/test_questions.csv) · [复核记录](data/benchmark/question_review.md)

## Phase 1.5 · Web 运行

已按官方 Dockerfile 生成 ARM64 前端镜像。在本机浏览器打开静态构建产物，验证原版 Video & Ask 页及上传面板显示，现场看到 95 MiB 限制。截图见 界面预览。预览使用独立静态服务，因此页面会显示会话 API 无可用响应。

AMD64 CPU 后端镜像与基于它的百炼适配镜像已构建。原版及适配版 Compose 均验证了 Nginx 转发 `/api/ping`，适配版也通过本机访问会话列表和原版上传页面。断网闲置的适配 worker 已启动且零重启，日志确认讯飞路径未加载 WhisperX、查询使用百炼视觉后端。CPU-only PyTorch 和 Decord 样片解码已经实测。Decord 的 `pip check` 平台元数据警告依旧存在。持久化与远程模型的带数据验收待后续验证。 [AMD64 构建与实测说明](docs/amd64_build.md) · 适配版 Compose 日志

后续启动从 `LightMem-Ego-main/` 执行，真实凭证只放在外层 `../.env`。账号与预算确认后，使用如下命令从本地镜像启动三个服务并绑定本机回环地址。

```bash
docker compose -p lightmem-ego-bailian --env-file ../.env -f compose.yaml -f ../configs/compose.mac.yaml -f ../configs/compose.apt-mirror.yaml -f ../configs/compose.bailian.yaml up --no-build -d --wait backend-api backend-workers frontend
curl --fail http://127.0.0.1:8000/ping
curl --fail http://127.0.0.1:8080/api/ping
```

Web 地址为 `http://127.0.0.1:8080/`。停止时用同样的文件参数运行 `stop`，保留会话、任务、索引和持久化文件。实际验收还需重新启动并验证独立 Session 可读取。

## Phase 1.6 · 在线验收

Level 1 仅提交一个 30 秒样片。Web 接收、哈希、转码、音频与关键帧提取通过。已离线修复并验证 1 毫秒纯音频尾段会多切一段的问题。2026-12-12 使用原上传 ID 续跑一次。讯飞接收了音频，创建转写任务仍返回 `11200 / licc failed`。百炼调用 0 次、费用 ¥0，讯飞成功转写 0 秒，账号扣费待核对。会话仍可按原 ID 恢复，Level 2–3 尚未开始。 首次实跑记录 · 原 ID 续跑记录

讯飞授权确认后，原上传 ID 再续跑一次。讯飞生成了两段转写，百炼生成了一条视觉证据，记忆构建因 AMD64 镜像缺少 `pandas` 停止。百炼使用 16,428 Token，按公开单价估算 ¥0.043302。新镜像已通过断网的 HippoRAG Parquet 写入和重新读取测试。问答和批量测试均尚未执行。 授权后续跑记录

修复镜像上线后，Level 1 同一样片端到端验收通过。转写和视觉描述已复用。记忆版本 3 含 8 条语义事实，文本向量 1024 维，视觉 FAISS 索引含 12 个 1152 维关键帧向量。混合检索命中原片段，Web 问答答对 0.0 秒画面的桌布图案和瓶盖颜色。百炼本轮新增 56,096 输入和 2,267 输出 Token，公开单价估算 ¥0.04291884，讯飞无新增调用。Level 2–3 尚未执行。 [端到端验收记录](results/level1/recovered.pZNhlY/report.md)

Level 3 已完成。5 个成片分别建库，30 道 Web 题均取得终态。人工听审确认后的正式准确率 4/30（13.3%），画面已核验子集 4/17（23.5%）。Recall@1 为 9/28（32.1%），Recall@5 为 17/22（77.3%）。Web 任务平均时延 7.35 秒。百炼按公开单价估算 ¥5.38173，讯飞转写约 45 分钟，两家的账户实扣待核实。 [Level 3 报告](results/level3/report.md) · [逐题结果](results/level3/results.csv)
