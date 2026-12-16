# 百炼纯 API 适配与本地验证

使用官方快照 `812e83c781f06e1b354ca1d6612c2acab9d10dd2`。独立 Compose 配置沿用原版服务入口，新增的协议适配镜像为 `lightmem-ego-backend-amd64:812e83c-bailian`。

| 模块 | 运行配置 | 接口适配 |
| --- | --- | --- |
| 记忆生成、检索 LLM | 百炼 `qwen-plus` | 沿用 OpenAI SDK、原有提示与结构校验。显式路由到 Chat Completions，发送 `enable_thinking=false`。结构化请求携带 JSON 格式提示。 |
| 关键帧描述、事件细化、上传视频的问答 | 百炼 `qwen3-vl-plus` | 沿用原版 JPEG 证据和解析流程，流式问答请求收集 usage。 |
| 文本 Embedding | 百炼 `text-embedding-v4`，1024 维 | OpenAI-compatible `/embeddings`。每次最多 10 条，按返回索引重排，校验数量、维度和有限值。 |
| 视觉 Embedding | 百炼 `tongyi-embedding-vision-plus-2026-03-06`，1152 维 | 单帧用 `image`，视觉查询用 `text`，片段用单条 `multi_images` 发送原版均匀采样的最多 16 帧，返回一个向量。三条路径共同使用此模型与维度。 |
| 语音识别 | 讯飞极速录音转写 | 沿用原版请求与签名。 |

选择视觉模型时核对了请求限制。此前候选的 `qwen3-vl-embedding` 每次最多接收 10 张图。通义视觉向量快照支持单次最多 64 张图并接受 Base64 图像，因而可保留原版 16 帧采样与每段一个向量，无需对外提供视频 URL。此变化属于推理模型选择。片段 ID、向量键、记忆结构、索引和检索评分逻辑沿用原版。使用独立的 Compose 持久化卷，让此前的向量和新模型生成的向量各自只在对应会话中使用。若上传链中的远程片段向量失败，上传任务会报告失败。

默认使用百炼华北 2（北京）共享端点。可选 `EM2MEM_BAILIAN_CHAT_URL` 用于北京工作空间域名，视觉 API 同步使用该域名的原生 DashScope 路径。请求密钥由后端读取。嵌入请求在每个进程内串行发送，连接超时 10 秒，默认读超时 60 秒，失败帧与索引数量不匹配时直接报错。百炼 LLM SDK 关闭自动重试，批生成最多同时发送 2 条。初次应只运行一段 30 秒样片。

[百炼接入域名](https://help.aliyun.com/zh/model-studio/base-url) · [Chat Completions](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/) · [文本向量协议](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api/) · [视觉向量协议与计费](https://help.aliyun.com/zh/model-studio/multimodal-embedding-api-reference) · [讯飞接口](https://www.xfyun.cn/doc/asr/speedTranscription/API.html)

## 已验证

- 原版 Compose 的 Nginx 容器能直连 API，宿主机通过 Nginx 的 `/api/ping` 得到真实后端响应。
- 适配镜像构建成功。使用无真实凭证、后端无外网的 Compose 再次验证 `/api/ping`、会话列表 JSON 和原版视频页面 HTTP 200。只在本机回环地址发布前端端口。
- 断网容器中的协议测试覆盖了 OpenAI SDK 的结构化、流式和异步请求、文本分批与顺序、真实样片抽帧、片段写入与原版视觉索引查询，以及错误形状拒绝。测试替换的是 HTTP 返回的数据，真实 API 鉴权、模型输出质量和费用仍待 30 秒试跑确认。

Compose 记录 · 协议测试日志

## 凭证就绪后的运行方式

在外层 `.env` 填写下列字段。该文件已设为 `0600`；适配构建从官方工作树读取源码，外层凭证文件位于构建上下文之外。

```dotenv
OPENAI_API_KEY=
EM2MEM_XFYUN_APP_ID=
EM2MEM_XFYUN_API_KEY=
EM2MEM_XFYUN_API_SECRET=
```

使用北京按量付费 API Key，并确认讯飞 AppID 已开通极速录音转写。账号授权与试跑预算确认后，在 `LightMem-Ego-main/` 执行：

```bash
docker compose -p lightmem-ego-bailian --env-file ../.env \
  -f compose.yaml -f ../configs/compose.mac.yaml \
  -f ../configs/compose.apt-mirror.yaml -f ../configs/compose.bailian.yaml \
  up --no-build -d --wait backend-api backend-workers frontend
```

默认访问 `http://127.0.0.1:8080/history-demo/`。依次验证一次 30 秒上传、预处理、两种向量、索引和问答，再核算账单。停止时在同一命令中把 `up --no-build -d --wait ...` 换为 `stop`。会话和索引由该 Compose 项目的专用卷保存。
