# EgoLife A1_JAKE DAY1 Web 测试集

数据来自 [lmms-lab/EgoLife](https://huggingface.co/datasets/lmms-lab/EgoLife/tree/143fb319be7aa5ae210c936bf4f0f3a86092afb0)。固定数据版本为 `143fb319be7aa5ae210c936bf4f0f3a86092afb0`。以匿名方式取得 A1_JAKE 的官方 QA JSON、DAY1 Dense Caption 与 Transcript 各 10 个 SRT，以及 DAY1 目录的文件名、大小和哈希。官方 QA 文件共 500 条，其中 102 条的提问日期为 DAY1。

## 测试区间

| 视频 | DAY1 时间区间（左闭右开） | 长度 | 原始片段数 | 原始大小 | 内容依据 |
| --- | --- | ---: | ---: | ---: | --- |
| video_01 | 11:22:00–11:30:00 | 8 分钟 | 16 | 202.1 MB | 整理箱子、转放物品、讨论邀请名单 |
| video_02 | 11:33:00–11:42:00 | 9 分钟 | 18 | 224.1 MB | 摆放纸箱和花束、讨论植物手工 |
| video_03 | 12:27:00–12:37:00 | 10 分钟 | 20 | 285.7 MB | 共同拼图、借还充电器 |
| video_04 | 13:13:00–13:21:00 | 8 分钟 | 16 | 239.1 MB | 安装架子、移动白板、讨论部件 |
| video_05 | 13:34:00–13:44:00 | 10 分钟 | 20 | 294.1 MB | 摆放厨房电器、讨论午饭 |
| 合计 | | 45 分钟 | 90 | 1,245,005,551 字节 | |

区间内每个 30 秒网格点均对应官方目录中的一个 MP4。已按固定版本的官方 SHA-256 和字节数校验 90 个原片。FFprobe 核对到每段视频轨均为 30.000 秒、600 帧，文件名时间与实测时长的边界连续。61 段音轨长 30.000 秒，29 段长 30.040 秒。将 SRT 相对时间加回其文件名的小时基准，再减去测试视频起点，可得到题库中的视频内毫秒。每个证据区间保留相交的原始 Clip ID，支持跨片段引用。

Level 1 使用 `DAY1_A1_JAKE_11230000.mp4`，13,703,896 字节，已按 Hugging Face LFS SHA-256 核对。macOS AVFoundation 读出 30.0 秒、H.264 1408×1408、20 fps 和 AAC 音轨。该片段位于 video_01 内，已完成单样片端到端验收。[Level 1 验收记录](../../results/level1/recovered.pZNhlY/report.md)

## 候选题与评分

正式题库共 30 道，每类 10 道，每段每类 2 道。2 道基于官方题改写，28 道基于字幕和画面编写，均保留原始来源。17 道通过画面核验（`verified_video`），其余 13 道通过用户人工听审（`verified_human_audio`）。[逐题复核与听审索引](question_review.md)

- 物品和对话题按目标物品、位置、人物或对话事实判分。语义一致的同义表达得 1 分。关键事实错误、漏答或无答案得 0 分。
- 总结题以题库答案列出的动作或事实为评分项。至少覆盖三分之二且无改变事件含义的实质错误，得 1 分。顺序题还需保持关键动作顺序。
- 若接口返回完整有序证据，证据和任一人工标注区间存在正长度交集时判为命中。接口仅返回精选证据或缺少对应排序时，相关 Recall@1 或 Recall@5 标记为暂不可测。请求失败记录原始状态及错误，空 usage 作缺失值。

[全套正式评分与原始 Web 结果](../../results/level3/report.md)

## 生成方式

FFmpeg 按文件时间拼接视频，保留原分辨率 1408×1408 和原帧率 20 fps，以 CPU 双遍 H.264 编码。原音频按各片段 30 秒视频边界对齐，裁掉上述 29 段各 40 毫秒的超出部分，并重新编码为 AAC 44.1 kHz 双声道。原始文件单独保留。成片目标约 90 MiB，验收上限为官方后端的 95 MiB。

如需在已有原片上重新核验，在 Baseline 目录执行以下命令。脚本优先使用项目 `.tools/` 内经哈希校验的 FFmpeg 和 FFprobe 二进制，实际版本为 6.0。 [工具发行页](https://github.com/eugeneware/ffmpeg-static/releases/expanded_assets/b6.1.1)

```bash
python3.12 scripts/download_video_clips.py all --jobs 10
python3.12 scripts/assemble_test_videos.py all --jobs 2
python3.12 scripts/assemble_test_videos.py all --jobs 2 --verify-only
```

[最终视频和实测时间映射清单](../processed/verified_manifest.json)
