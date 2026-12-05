# ComfyUI 工作流

`active/` 保存退役前使用的 22 个中文界面工作流，`historical/` 保存旧 H3 量化版 05、06、09 和旧 FLUX.2 FP8 版 11。编号沿用开发时的编号，便于定位文档和模型。每个 JSON 可以直接拖入 ComfyUI 前端。输入图需要自行选择，26 需要同一场景的姿态图和深度图。示例描述和歌曲歌词使用新写的公共示例。

`api/` 中的 24 个 JSON 是可作为 ComfyUI `POST /prompt` 请求 `prompt` 字段的图。08 和 09 只提供界面图。API 图与同号界面图可能采用不同的尺寸、时长或种子，运行前可查看节点输入。选用的原始资料包括项目的安装脚本输出、质量预设及最终发布的加速或控制图。23 使用双阶段 LTX 采样；25 使用 H3 软件节奏控制节点；26 使用 JLC 双分支和动态适配节点。

| 编号 | 工作流用途 | 上游模板或组件 |
|---|---|---|
| 01、02 | FLUX Klein 和 SDXL 文字生图 | Comfy Org 的 `image_flux2_klein_text_to_image`、`image_sdxl_simple` |
| 03、08 | Wan 5B 无声视频草稿、720p 视频 | `video_wan2_2_5B_ti2v`；08 沿用官方配置 |
| 04、07 | ACE 配乐、中文歌曲 | `audio_ace_step_1_5_checkpoint` |
| 05、06、09、17、18 | H3 文字／图片生成有声视频 | `video_minimax_h3_t2v`、`video_minimax_h3_i2v`，分为量化与非量化变体 |
| 10、12 | Qwen-Image 文字生图与改图 | `image_qwen_image_2_1_t2i`、`image_qwen_image_2_1_image_edit` |
| 11、24 | FLUX.2 Dev 写实生图 | FLUX.2 原生节点、`image_flux2_text_to_image` |
| 13、14 | ACE XL 中文歌曲、纯音乐 | `audio_ace_step1_5_xl_sft` |
| 15、16、21 | Wan14B 双噪声阶段图生视频、低内存及四步变体 | `video_wan2_2_14B_i2v`、LightX2V LoRA |
| 19、25 | H3 多素材参考有声视频 | `video_minimax_h3_r2v`，25 增加 H3 软件节奏控制 |
| 20 | MiniMax Music 3 歌曲 | `audio_minimax_music_3` |
| 22 | Illustrious XL 插画 | 原生 SDXL 采样节点和 Illustrious XL v2.0 checkpoint |
| 23 | LTX-2.3 双阶段有声视频 | Comfy Org 的 `video_ltx2_3_i2v`，来源修订 `cd0fcd08bc84a242f6073c5440d85a3f0eb817a9` |
| 26 | FLUX.2 姿态与深度双控制 | FLUX.2 Dev、JLC-Flux2-ControlNet 和本项目的动态适配节点 |

图中的模型名、节点类型、子图关系、采样设置及中文操作说明沿用本地版本。原工作流文件名中出现的“无审”“无损无审”系历史显示名称。实际运行效果取决于下载的模型、插件和输入。公开版做过 JSON 解析、子图和 API 连线检查；这些检查不启动 GPU，也不验证出图质量。

## 来源与许可

部分工作流改编自 Comfy Org 的 MIT 许可模板，上游版权声明和许可全文随附。模型下载应遵循各模型发布者的条款。使用 JLC 节点的图需要单独安装相应版本的插件。[Comfy Org 模板](https://github.com/Comfy-Org/workflow_templates/tree/main/templates) · [上游许可副本](LICENSE-Comfy-Org.txt) · [JLC 插件](https://github.com/Damkohler/JLC-Flux2-ControlNet)
