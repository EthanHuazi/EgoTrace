# EgoTrace · 视迹

面向第一视角视频的个人空间记忆与问答系统。本科毕业设计基于 LightMem-Ego 的 Web 流程，可上传视频、构建记忆、进行文本与视觉混合检索，并从回答中的时间位置回看视频。

## 代码与运行

- `LightMem-Ego-main/` 包含上游源码和本项目的本地适配。上游基线为提交 `812e83c781f06e1b354ca1d6612c2acab9d10dd2`，保留原有许可证与版权声明。[上游项目](https://github.com/zjunlp/LightMem-Ego) · [上游许可证](LightMem-Ego-main/LICENSE)
- `configs/`、`docs/` 提供 Apple Silicon 下的 AMD64 CPU 后端构建、百炼推理和讯飞转写配置。[AMD64 构建](docs/amd64_build.md) · [百炼适配与启动](docs/bailian_adapter.md)
- 用 `configs/remote.env.example` 创建仓库根目录的 `.env` 并填写自己的凭证。先按构建文档准备 AMD64 基础后端镜像，再从仓库根目录执行以下命令。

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

启动后打开 [本地 Web 问答页](http://127.0.0.1:8080/history-demo/)。首次使用时，上传准备好的视频并等待记忆构建完成。

## 数据与评测

五个测试视频来自 EgoLife A1_JAKE DAY1，总长 45 分钟。题库包含 30 道已复核的物品寻找、对话回忆与生活总结题。源数据由官方仓库提供，可以按固定版本和清单准备。[官方数据](https://huggingface.co/datasets/lmms-lab/EgoLife/tree/143fb319be7aa5ae210c936bf4f0f3a86092afb0) · [数据准备与题库](data/benchmark/dataset_description.md)

Level 1 跑通单样片端到端流程。Level 3 使用五个独立会话执行 30 道题，正式准确率为 4/30（13.3%），Web 任务平均时延为 7.35 秒。[单样片报告](results/level1/recovered.pZNhlY/report.md) · [正式评测报告](results/level3/report.md) · [逐题结果](results/level3/results.csv) · [项目进度](STATUS.md)
