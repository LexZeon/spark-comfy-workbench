# Spark Comfy Workbench

Windows ARM64 / NVIDIA RTX Spark 的本地 ComfyUI 创作工作台源码归档。这里保存运行管理脚本、自编节点、模型转换及验收工具，以及用于图片、有声视频和音乐的中文工作流。

| 目录 | 内容 |
|---|---|
| `workflows/` | 中文工作流、退役模板与 API 示例；上游来源和许可见目录说明 |
| `custom_nodes/` | H3 节奏控制、JLC 双控制适配、原生文本条件状态检查 |
| `workbench/` | Windows 启停、队列监控和工作流备份 |
| `runtime-tests/` | 运行管理和节点的测试 |
| `tooling/` | 部署、转换、工作流构建和验收代码 |

原部署使用原生 ARM64 Python 3.13、PyTorch 2.14 和 ComfyUI 0.42。源码归档中的示例需要自行提供符合相应许可的权重和素材。工作流中保留的旧名称是原界面的标签。原生文本条件节点可以观察或验证张量，权重和推理行为由加载的模型决定。

## 上游组件

- ComfyUI 核心基线为 [Comfy-Org/ComfyUI](https://github.com/Comfy-Org/ComfyUI)，提交 `d07dff4565ea9804277fff8cdfa0c817e08c3d44`。
- 姿态与深度控制使用 [Damkohler/JLC-Flux2-ControlNet](https://github.com/Damkohler/JLC-Flux2-ControlNet)。基线提交为 `3de82c9acb8b10ae58451e129845fbc673ecbf52`，自编适配器在 `custom_nodes/`。
- 模型来源及部署时登记的文件大小、摘要见 [`tooling/model-sources.json`](tooling/model-sources.json)。本地转换产物的文件摘要对应转换后的版本。获取上游权重时请使用其模型卡中的许可和下载入口。

## 许可证

本项目原创代码以 GNU General Public License v3.0（GPL-3.0-only）公开。工作流中源于上游的模板保留目录说明中的许可证与署名。第三方组件及权重由各自的许可证管理。
