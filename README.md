# Town Story Engine

**本分支贡献者 · Contributors**　[Lile-stu](https://github.com/Lile-stu) · Codex
本仓库记录 [Lile-stu 分支](https://github.com/Lile-stu/town-story-engine) 对 Roblox 模型导入和 Blender 渲染的改进。源码基于 [Town Story Engine](https://github.com/CocajolaOffical/town-story-engine)，保留 [MIT 许可证](LICENSE)。

## 新增与改进

| 功能 | 改动 | 已知限制 |
| --- | --- | --- |
| 新版网格 | 读取 MeshContent 和 TextureContent，解码 Roblox 7.00 的 Draco 压缩网格，修复部分配件只显示方块的问题。 | 当前覆盖 COREMESH 第 2 版。 |
| 角色面部 | 识别经典圆头，沿头部弧面展开正脸贴花，保留透明区域。 | 头型由几何近似生成，尺寸和接缝可能与原版有差异。 |
| 曲面贴花 | 按贴花朝向筛选三角面，将图案投射到对应表面，减少袖口和脸部悬空方片。 | 复杂曲面的边缘和多层贴花仍可能有偏差。 |
| 贴图缺失 | 主纹理不可用时保留模型几何和基础颜色。 | 不能恢复源文件中缺少的图片。 |
| 关节动作 | 保存二进制模型中的 Motor6D 和焊接关系，按部件名称应用内置 R6 或 R15 动作。 | 刚性部件绑定，暂不支持蒙皮变形和脚本驱动行为。 |
| 火焰和烟雾 | 将部件上的 Fire、Smoke 近似为随时间变化的 Blender 体积效果。 | 需主动开启，暂不支持 Trail。 |

## 使用新版导入器

在仓库根目录运行以下命令。已有旧版转换结果时，重新转换才能生成关节和贴花数据。下载未缓存的资源需要在本机配置 ROBLOX_API_KEY，密钥不要提交到 Git。

```shell
python -m pip install -r requirements.txt
python -m rbx.model 15001916987
```

在 Blender 场景的 props 列表里给兼容模型添加动作。下面的模型使用 R15，行走从第 1 帧开始。位移由场景路径单独控制。

```json
{"kind":"model","id":"4963204911","pos":[0,0,0],"motion":"walk","rig_type":"r15","first_frame":1,"effects":true}
```

省略 motion 和 effects 时保持静态。动作名称可在 assets/anims/r15.json 和 assets/anims/r6.json 中查看。导入器不执行模型内的 Roblox 脚本。

## R6 裂口表情

在传给 `bounce/render/blender_render.py` 的场景 JSON 顶层加入 `split_face`。键名与 actors 里的角色名一致。每个数对依次表示帧号和形态，0 为微笑，1 为锯齿细缝，2 为完全张开。Blender 在帧间插值。

```json
{"split_face":{"hero":[[1,0],[18,0],[35,1],[46,1],[54,2],[87,2],[100,1],[115,0]]}}
```

启用后会在本次渲染中替换该角色的头部几何，原来的表情贴图切换不再生效。未指定的角色保持原样。使用标准尺寸 R6 黄发角色验证了 120 帧的开合过程。头部配饰会随开合抬起，帽子和其他发型可能需要单独调整。

## 验证记录

- 使用 Python 3.12 和 Blender 5.3.1 重新转换并渲染了 11 款模型。检查了经典圆头、三头角色、巨蛛和新版压缩网格。
- 使用场景入口给一个 R15 模型绑定行走动作，确认 15 条轨道生成了关键帧。其他角色的动作兼容性需逐个验证。
- 运行 `python -m unittest -v test_model_import` 可离线检查新版网格、截断数据、经典圆头贴花和旧版网格读取。
