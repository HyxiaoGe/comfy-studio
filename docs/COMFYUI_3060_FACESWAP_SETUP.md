# 3060 ComfyUI 换脸节点与模型安装指南

本文档记录局域网常驻算力机（`windows` / `DESKTOP-K5VQNSF`，`192.168.1.250:8188`，RTX 3060 12GB）上配置 **Comfy Studio V3「图片换脸」模块** 所需的插件与模型文件。

> **当前状态：已完成 V2.3 金字塔无痕换脸主引擎全套部署并验收通过（2026-12-05）**
> - **安装根目录**：`D:\ComfyUI\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable`（内置 `Python 3.13.14` + `PyTorch 2.14.1+cu130` + `ONNXRuntime-GPU 1.32.0`）
> - **后台启动脚本**：`D:\ComfyUI\run_comfyui_background.bat`（日志位于 `D:\ComfyUI\comfyui_server.log`）
> - **已装自定义节点**（源码同步存档于本仓库 `docs/comfy_custom_nodes/`）：
>   - `studio_facefusion_v2`（主力统一引擎：`StudioFaceFusionProSwap` V2.3 节点，集成 Auto 姿态路由、Umeyama 闭式对齐、内缩安全 T 区掩膜、4 层 Burt-Adelson 拉普拉斯金字塔多频段防画皮融合、2D 高低频分离 LAB 匀光、镜头清晰度与传感器颗粒自适应匹配、以及 XSeg + BiSeNet 刘海/碎发/深色镜框护盾）
>   - `studio_janitor`（无痕物理擦除与内存特征清空路由 `/studio/cleanup`）
>   - `comfyui-reactor-node`（硬件回退备用节点）
> - **已就绪核心模型**：
>   - **姿态自适应换脸骨干**：`models/insightface/inswapper_128.onnx`（正脸/微侧脸自然神态主力）、`models/hyperswap/hyperswap_1a_256.onnx`（大侧脸原生 256 稳健路由）、`models/hyperswap/hyperswap_1c_256.onnx`（可选高立体骨干）
>   - **检测与语义分割**：`models/insightface/models/buffalo_l/*`、`models/facefusion/xseg_3.onnx`、`models/facefusion/bisenet_resnet_34.onnx`
>   - **面部超分修复**：`models/facerestore_models/GPEN-BFR-512.onnx`（默认首选）、`codeformer-v0.1.0.pth`、`GFPGANv1.4.pth`

整套配置完成后，单张换脸 + 面部高清修复耗时约 **1~2.5 秒**，显存占用约 **2.5~3.5 GB**。

---

## 一、 最终目录结构速览

安装完成后，确保你的 `ComfyUI/` 目录下具备以下红框关键文件：

```text
ComfyUI/
├── custom_nodes/
│   ├── studio_facefusion_v2/               # 1. [核心] V2.3 金字塔无痕换脸节点 (源码见 docs/comfy_custom_nodes/studio_facefusion_v2)
│   ├── studio_janitor/                     # 2. [核心] 隐私无痕擦除路由 /studio/cleanup (源码见 docs/comfy_custom_nodes/studio_janitor)
│   └── comfyui-reactor-node/               # 3. [备用] ReActor 硬件回退节点
└── models/
    ├── hyperswap/
    │   ├── hyperswap_1a_256.onnx           # 4. [必装] 大角度侧脸 256px 换脸骨干
    │   └── hyperswap_1c_256.onnx           # 5. [可选] 高锐度立体换脸骨干
    ├── facefusion/
    │   ├── xseg_3.onnx                     # 6. [必装] XSeg 通用前景遮挡分割模型
    │   └── bisenet_resnet_34.onnx          # 7. [必装] BiSeNet 19类面部皮肤/头发/眼镜解析模型
    ├── insightface/
    │   ├── inswapper_128.onnx              # 8. [必装] 正脸/微侧脸自然神态换脸骨干
    │   └── models/
    │       └── buffalo_l/                  # 9. [必装] 人脸检测与 ArcFace 特征提取包 (det_10g.onnx 等 5 个文件)
    └── facerestore_models/
        ├── GPEN-BFR-512.onnx               # 10. [默认首选] 忠实原貌面部超分模型
        ├── codeformer-v0.1.0.pth           # 11. [可选] CodeFormer 高保真修复模型
        └── GFPGANv1.4.pth                  # 12. [可选] GFPGAN 五官修复模型
```

---

## 二、 安装 `comfyui-reactor-node` 插件

> **注意**：原作者仓库已迁至 **Codeberg**（原 GitHub 仓库已停用），请使用下方最新官方地址。

### 方式 A：通过 ComfyUI Manager 安装（最省心）
1. 打开浏览器访问 `http://192.168.1.250:8188` -> 点击右下角/顶栏 **Manager** -> **Custom Nodes Manager**。
2. 搜索 `ReActor`（认准作者 **Gourieff**，`ComfyUI-ReActor` / `comfyui-reactor-node`），点击 **Install**。
3. 如果弹出的终端自动完成了依赖安装，跳至「第三步：下载并放置模型」。

### 方式 B：命令行手动克隆与安装依赖（推荐，可控性高）

进入 ComfyUI 的 `custom_nodes` 目录克隆代码：

```bash
cd /path/to/ComfyUI/custom_nodes
git clone https://codeberg.org/Gourieff/comfyui-reactor-node.git
cd comfyui-reactor-node
```

接着**使用 ComfyUI 自身对应的 Python 环境**执行安装脚本：

* **情况 1：Linux / Windows 虚拟环境（`.venv` 或 `venv`）**
  ```bash
  /path/to/ComfyUI/.venv/bin/python install.py
  # 确保安装 GPU 版 ONNX Runtime（3060 显卡加速关键）：
  /path/to/ComfyUI/.venv/bin/pip install -U onnxruntime-gpu
  ```

* **情况 2：Windows 官方便携包（`ComfyUI_windows_portable`）**
  在 `ComfyUI_windows_portable` 根目录下打开 CMD / PowerShell：
  ```powershell
  .\python_embeded\python.exe ComfyUI\custom_nodes\comfyui-reactor-node\install.py
  .\python_embeded\python.exe -m pip install -U onnxruntime-gpu
  ```
  > **Windows 常见避坑**：若 `pip install insightface` 报错提示缺少 `Microsoft Visual C++ 14.0`，无需安装庞大的 Visual Studio，可直接安装 ReActor 官方提供的预编译 `.whl`（对应你的 Python 版本，如 3.11 或 3.12）：
  > ```powershell
  > # 先看 Python 版本：.\python_embeded\python.exe --version
  > # Python 3.11 示例：
  > .\python_embeded\python.exe -m pip install https://hf-mirror.com/datasets/Gourieff/ReActor/resolve/main/insightface/insightface-0.7.3-cp311-cp311-win_amd64.whl
  > # Python 3.12 示例：
  > .\python_embeded\python.exe -m pip install https://hf-mirror.com/datasets/Gourieff/ReActor/resolve/main/insightface/insightface-0.7.3-cp312-cp312-win_amd64.whl
  > ```

---

## 三、 下载并放置核心模型（附国内 `hf-mirror` 加速直链）

如果 3060 机器为 Linux（或 WSL / Git Bash），可直接在 `ComfyUI` 根目录下执行以下命令一键下载到位；Windows 也可直接复制下方链接用浏览器/下载器下载后放入对应文件夹：

### 1. 必装：换脸主模型 `inswapper_128.onnx`
目标路径：`ComfyUI/models/insightface/inswapper_128.onnx`

```bash
mkdir -p /path/to/ComfyUI/models/insightface
curl -L -o /path/to/ComfyUI/models/insightface/inswapper_128.onnx \
  https://hf-mirror.com/datasets/Gourieff/ReActor/resolve/main/models/inswapper_128.onnx
```

### 2. 必装：InsightFace 人脸分析包 `buffalo_l`
目标目录：`ComfyUI/models/insightface/models/buffalo_l/`（解压后该文件夹内直接躺着 `det_10g.onnx`、`w600k_r50.onnx`、`1k3d68.onnx`、`2d106det.onnx`、`genderage.onnx` 共 5 个文件，注意不要多套一层文件夹）。

```bash
mkdir -p /path/to/ComfyUI/models/insightface/models/buffalo_l
curl -L -o /tmp/buffalo_l.zip \
  https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip
unzip -o /tmp/buffalo_l.zip -d /path/to/ComfyUI/models/insightface/models/buffalo_l/
```
*(若 GitHub Releases 下载慢，也可访问 `https://hf-mirror.com/datasets/Gourieff/ReActor/tree/main/models/buffalo_l` 下载该目录下的 5 个 `.onnx` 文件放入 `models/insightface/models/buffalo_l/`。)*

### 3. 强烈推荐：面部高清修复模型（消除 128px 模糊贴图感）
目标目录：`ComfyUI/models/facerestore_models/`

```bash
mkdir -p /path/to/ComfyUI/models/facerestore_models

# 下载 CodeFormer（细节与肤质还原自然，默认首选）
curl -L -o /path/to/ComfyUI/models/facerestore_models/codeformer-v0.1.0.pth \
  https://hf-mirror.com/datasets/Gourieff/ReActor/resolve/main/models/facerestore_models/codeformer-v0.1.0.pth

# 下载 GFPGAN v1.4（五官锐化清晰，可选切换）
curl -L -o /path/to/ComfyUI/models/facerestore_models/GFPGANv1.4.pth \
  https://hf-mirror.com/datasets/Gourieff/ReActor/resolve/main/models/facerestore_models/GFPGANv1.4.pth
```
*(注：首次调用面部修复时，插件还会自动下载轻量检测权重 `retinaface_resnet50.pth` / `parsing_parsenet.pth` 至 `ComfyUI/models/facedetection/`；若算力机完全禁外网，也可在 `https://hf-mirror.com/datasets/Gourieff/ReActor/tree/main/models/detection` 提前下载放入 `ComfyUI/models/facedetection/`。)*

---

## 四、 重启 ComfyUI 与一行命令验收

1. **重启 3060 机器上的 ComfyUI 服务**，观察启动日志中出现 `[ReActor] - STATUS - Running ... Device: CUDA` 即表示 GPU 加速加载成功。
2. 在你的开发机（Mac）或 Dev 服务器上执行以下探测命令验证接口就绪：

```bash
curl -s http://192.168.1.250:8188/object_info/StudioFaceFusionProSwap | head -c 400
```

* 如果返回包含 `"StudioFaceFusionProSwap"` 的 JSON，说明 **V2.3 金字塔无痕换脸引擎 100% 安装就绪**！
* 启动新版 Comfy Studio V3 后，顶栏算力胶囊也会自动识别并亮起 **「🟢 3060 在线 · V2.3 无痕引擎就绪」**。
