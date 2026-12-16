# AMD64 CPU 后端复现

适用于官方 Web 快照 `812e83c781f06e1b354ca1d6612c2acab9d10dd2`。上游 `decord==0.6.0` 在 Linux ARM64 缺少可安装的发行包。Docker Desktop 在 Apple Silicon 上运行 Linux AMD64 CPU 后端，前端继续使用原生 ARM64 镜像。

原版 AMD64 构建长期停在 Debian 依赖下载。对比探测中，官方 CDN 的请求约 26 KB/s，清华镜像的同一范围请求约 2.29 MB/s。后续保留 Debian 钥匙环和 APT 签名校验，主仓库使用镜像，安全仓库同时保留镜像与官方源以解析最新可用版本。两个不带镜像的构建进程及已替代的重试已停止。Dockerfile 中的项目依赖版本沿用上游，Python 包安装使用清华 PyPI 镜像。[Debian 镜像说明](https://mirrors.tuna.tsinghua.edu.cn/help/debian/) · [PyPI 镜像说明](https://mirrors.tuna.tsinghua.edu.cn/help/pypi/)

## 构建镜像

从外层目录运行以下命令。先准备并校验 AMD64 Python 3.11 的两份官方 CPU wheel。当前复现目录已保留核验过的副本，可以直接使用构建命令。

```bash
mkdir -p .tools/verified-cpu-wheels
(
  cd .tools/verified-cpu-wheels || exit 1
  get_wheel() {
    local name="$1" sha="$2" url="$3"
    if test -f "$name"; then
      printf '%s  %s\n' "$sha" "$name" | shasum -a 256 -c -
    else
      curl -fSL -C - -o "$name.part" "$url" &&
      printf '%s  %s\n' "$sha" "$name.part" | shasum -a 256 -c - &&
      mv -n "$name.part" "$name"
    fi
  }
  get_wheel 'torch-2.7.1+cpu-cp311-cp311-manylinux_2_28_x86_64.whl' \
    a1684793e352f03fa14f78857e55d65de4ada8405ded1da2bf4f452179c4b779 \
    'https://download-r2.pytorch.org/whl/cpu/torch-2.7.1%2Bcpu-cp311-cp311-manylinux_2_28_x86_64.whl' &&
  get_wheel 'torchvision-0.22.1+cpu-cp311-cp311-manylinux_2_28_x86_64.whl' \
    4e0cbc165a472605d0c13da68ae22e84b17a6b815d5e600834777823e1bcb658 \
    'https://download-r2.pytorch.org/whl/cpu/torchvision-0.22.1%2Bcpu-cp311-cp311-manylinux_2_28_x86_64.whl'
)
```

```bash
cd LightMem-Ego-main
docker build --platform linux/amd64 \
  --build-context cpu_wheels=../.tools/verified-cpu-wheels \
  -f ../configs/backend.mirror.Dockerfile \
  -t lightmem-ego-backend-amd64:812e83c .
```

Compose 启动或停止时，在原版和 macOS 覆盖文件之后加入 `-f ../configs/compose.apt-mirror.yaml`。该覆盖仅让 `backend-api` 和 `backend-workers` 复用同一 AMD64 镜像。真实远程推理仍依赖凭证和协议适配。

## 实测结果

- 镜像 `lightmem-ego-backend-amd64:812e83c` 已构建完成。镜像 ID 为 `sha256:47446035e6d32226f3057712a7a51efe0132d85df05efbfc26022a9bf39adf8b`。
- 在 `--network none` 的 Linux AMD64 容器中，通过原版入口启动 FastAPI，`/ping` 返回 HTTP 200。运行时实际导入了 PyTorch 2.7.1+cpu、Torchvision 0.22.1+cpu、OpenCV 4.13.0、FAISS 1.14.2 和 Decord 0.6.0。CUDA 不可用。
- Decord 读取实际 EgoLife 30 秒样片，报告 600 帧，并成功解码第一帧和最后一帧。FFprobe 也成功识别该样片。
- `pip check` 仍报 Decord 平台标签警告。官方 wheel 文件名标记 `py3-none-manylinux2010_x86_64`，包内 WHEEL 元数据标记 `cp36-cp36m-manylinux2010_x86_64`。Python 3.11 支持前者，后者触发检查。保留了官方包，运行时结果通过上述实测记录。

完整构建日志 · 离线运行日志
