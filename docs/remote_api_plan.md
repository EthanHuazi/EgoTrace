# 纯 API 推理可行性与开通清单

本文记录 2026-12-11 的初步选型和报价。2026-12-12 的实际适配采用支持 16 帧多图序列的百炼视觉模型，接入方案与凭证要求见 [百炼适配与本地验证](bailian_adapter.md)。该实现的实际费用以授权后的试跑账单为准。

以官方 `main` 的固定快照 `812e83c781f06e1b354ca1d6612c2acab9d10dd2` 为审查对象。以下按百炼华北 2（北京）报价，模型均为候选。配置值和价格截至 2026-12-11 核对。

| 项目模块 | 服务与候选模型 | 端点与凭证 | 计费与适配 |
| --- | --- | --- | --- |
| 事件总结、语义抽取、长期记忆、检索 LLM、最终问答 | 阿里云百炼 `qwen3.5-plus-2026-04-20`，使用约束结构化输出与必要的图像输入 | `POST https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions`，百炼工作空间 ID 与 API Key | 每百万 Token 输入 ¥0.80，输出 ¥4.80，单次输入不超过 128K。需对原版 LLM 的模型路由、名称校验和参数兼容层做协议适配。 |
| 关键帧描述、视频事件理解 | 百炼 `qwen3-vl-plus` | 同一 Chat Completions 端点与 Bearer Key | 每百万 Token 输入 ¥1，输出 ¥10，单次输入不超过 32K。原版上传链把抽取的 JPEG 关键帧按 OpenAI `image_url` 发送。需通测响应 JSON 和参数兼容性。 |
| 文本向量 | 百炼 `text-embedding-v4`，默认 1024 维 | 同一工作空间 `POST /compatible-mode/v1/embeddings`，Bearer Key | 每千输入 Token ¥0.0005。需要本地无推理协议服务，将 `/embed/texts` 转为 `model,input,dimensions,encoding_format`，按 `data[].index` 排序还原 `embeddings`，批次上限 10。 |
| 视觉帧、片段向量及其文本查询向量 | 百炼 `qwen3-vl-embedding`，建议同用默认 2560 维 | `POST https://dashscope.aliyuncs.com/api/v1/services/embeddings/multimodal-embedding/multimodal-embedding`，Bearer Key | 按每千输入 Token，图片/视频 ¥0.0018，文本 ¥0.0007。需转换 `input.contents`、`parameters.dimension` 和 `output.embeddings`。原版会交出容器内路径，图片可用 JPEG Base64。百炼视频参数要求可访问 URL，片段输入仍需确定经授权可用的传输方式。 |
| 上传视频的 ASR | 讯飞极速录音转写大模型 | `https://upload-ost-api.xfyun.cn/file/upload`（大文件用 `/file/mpupload/*`），`https://ost-api.xfyun.cn/v2/ost/pro_create` 和 `/v2/ost/query`。需开通该产品并提供 AppID、APIKey、APISecret | 官方实现走此接口，凭证通过签名使用。按账号开通的音频配额和套餐核算，当前无可核实的账号实际单价或余额。无需协议适配。 |
| 视频处理与持久化 | FFmpeg、FFprobe、会话/任务文件、FAISS 与 NumPy | 本地 CPU 与 Compose 的 `docker-data/` 挂载 | 无模型 API 和数据库账号。 |

[百炼 Chat Completions](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/) · [百炼模型价格](https://help.aliyun.com/zh/model-studio/model-pricing) · [视觉理解定价](https://help.aliyun.com/zh/model-studio/qwen3-vl-plus) · [文本向量协议](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api/) · [多模态向量协议](https://help.aliyun.com/zh/model-studio/multimodal-embedding-api-reference) · [讯飞极速录音转写 API](https://www.xfyun.cn/doc/asr/speedTranscription/API.html)

## 源码查到的配置边界

- `online_video_upload.py` 的上传任务在 `backend-api` 进程提交，会在同一服务运行预处理、证据构建和索引子进程。配置与 API 和 worker 两边都有关。官方本地脚本会按配置启动本地服务，Compose worker 入口的模型容器由独立 profile 提供。
- `llm_wrapper.py` 依模型名选择路由。部分记忆调用的 `qwen3*` 会进入本地 Qwen3VL 路径。显式选择 OpenAI 路由的问答调用仍受 `openai_gpt.py` 模型表限制。配置百炼 Base URL 只能解决 HTTP 路由，需显式允许百炼模型通过 OpenAI-compatible 客户端。继续固定原来的提示、算法和响应结构。
- `remote_text_embedding.py` 在 `/health` 等待 `status=ok` 和 `model_loaded=true`，再在 `/embed/texts` 取顶层 `embeddings`。百炼响应形状和鉴权有差异。网关健康检查应只检查进程及配置，不能为每次活跃性探测生成一个向量。
- `vlm2vec_runtime.py` 的远程帧路径接收 `/embed/images` 的 `image_paths` 和 `/embed/texts` 的文本。网关须能读指定会话目录，限制可读范围，处理合法路径，按输入顺序返回顶层 `embeddings`。避免把内网、任意本地路径或鉴权信息输出到日志。
- 上传的 30 秒片段另走 `online_memory/build_em2mem_memory.py` 的 `encode_video`，检索走 `EmbeddingModel.encode_vis_query`。直接将 `EM2MEM_SKIP_VISUAL_EMBEDDING` 改成 0 会加载本地模型。需要单独接入现有视觉包装器的远程实现，同时保留一段一个向量、原有文件键和检索逻辑。若可批准的服务只接受 URL，应先确认现有可用媒体传输方式及权限，或者验证接受项目既有抽帧输入的等价远程接口。若为此必须改动采样或检索策略，需要先确定变化对 Baseline 的影响。
- 跨模态建库和查询使用同一多模态模型、维度和规范化方式。纯文本索引用 `text-embedding-v4`。两个向量空间各自在原对应索引内使用。需用真实图片、片段和正负文本验证向量尺寸、返回次序与匹配次序，并使用独立的新 Session 重建缓存和索引。
- 官方模板的视觉默认 `mock`、文本默认 `local`。只在部署审查中读取这些缺省项。远程模板显式选 `remote`，使用 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`，并保留上传默认跳过旧视觉分支。在协议依赖齐备前，它只是一份配置草案。

## 费用估算与 Level 1 控制

下例按一个 30 秒视频和少量查询预算估算，假定各请求都在表内最低阶梯且没有免费额度。LLM 假设 30,000 输入、5,000 输出 Token，对应 ¥0.048。VLM 假设 6,000 输入、500 输出，对应 ¥0.011。文本向量假设 5,000 Token，对应 ¥0.0025。视觉向量假设 16,000 图片/视频 Token 与 500 文本 Token，对应 ¥0.02915。合计 **约 ¥0.091 + 讯飞实际转写费**。以上是假设用量，须用首次实跑的 usage 或账单替换。

按片段线性外推，8 分钟约 ¥1.45、45 分钟约 ¥8.16，另计讯飞、长上下文阶梯、额外问答、媒体传输及重试。此估算用于账户授权前讨论，阶段放行以真实用量和授权预算为准。

初次串行上传 1 段，再提交单个问题。协议网关建议连接超时 10 秒、嵌入请求 60 秒，先以并发 1 和保守速率启动。只对确定未提交的网络请求或服务明确拒绝的 429 做有限退避。计费 POST 发生超时后，先核对任务或账单。项目中的 SDK 与外层各有重试，拟用已核实选项压低外层次数，同时验证 VLM SDK 的默认重试和结构化输出降级请求，避免重复计费。

需要用户在本机受保护的 `.env` 提供或配置百炼北京工作空间 ID 与 API Key、讯飞 AppID/APIKey/APISecret。还需确认首次实测预算，包括是否允许余额付费以及可用配额。工作空间与模型可用性应以账号控制台确认。密钥放后端环境文件中，前端构建只接收前端 URL，日志和证据保存前脱敏。
