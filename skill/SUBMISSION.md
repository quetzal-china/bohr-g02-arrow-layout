# G02｜关系图的箭头校正与版面重排 — 提交说明

## 好任务

本 Skill 面向科研论文流程图、机制示意图与框架图中的**有向箭头校正与横竖版面重排**任务：
- **适用对象与场景**：已有科研关系图位图（`/input/original.png`），但存在箭头画反、连错端点、关系类型表达不准确（如激活箭头与抑制 T 型端头混淆、双向关系缺头）等问题，或需要将横版关系图重排为竖版（`LR -> TB`）、竖版重排为横版（`TB -> LR`）以适配论文单栏/双栏排版。
- **典型输入与期望产出**：输入包含原图 `/input/original.png`、权威节点与有向关系清单 `/input/relations.json`、任务说明 `/input/task.md`、能力范围 `/input/capability_scope.json` 及运行资源声明 `environment/resources.yaml`；产出实际生成的重排关系图 `/app/output/figure.png`、逐项对照的修改说明 `/app/output/changes.md`，以及满足 `output_contract` 的 `/app/output/result.json`。
- **明确不处理的情况**：本 Skill 不负责从零推导新的生物/物理机制或自行更改输入给定的科学关系；不得通过删除节点、删减标签或省略边来换取版面空间；不承诺输出原生可编辑矢量源文件（如 `.ai`/`.pptx`）。
- **为什么值得做**：科研改图时，直接用自然语言让生图模型“把箭头改对并改竖排”极易出现方向照抄原图、汇聚箭头粘连、横竖版比例失控或漏掉节点；将图论拓扑分层、防交叉布局规划与严格定量审计固化为可复用 Skill，可显著提升复杂机制图重排的稳定性与可复现性。

## 好作品

本 Skill 采用**入口指引 + 5 个零 `cv2` 确定性脚本 + 规范参考文档**的模块化架构，全部为纯 UTF-8 文本文件：
- **入口 `SKILL.md`**：定义 Mandatory Step 0（强制先读 `/input/task.md`、`/input/case.json`、`/input/relations.json`、`/input/capability_scope.json` 与 `environment/resources.yaml`）、科学保真与版面铁律，以及 5 步闭环执行流程。
- **`scripts/inspect_g02.py`**：宽容解析多种 `relations.json` schema（`nodes`/`entities` + `edges`/`relations`/`connections`、`source`/`target`、`from`/`to` 及字符串简写，包括左向箭头 `A ← B`/`A <- B` 自动交换端点、中缀标签 `A --activates--> B`/`A -inhibits-| B`/`A <--feedback-- B` 无幽灵节点提取，以及不可解析文本写入 `unparsed_relations` 绝不静默丢弃），提取 `original.png` 尺寸/方向/背景色/主色板，自动识别目标横竖版流向（`TB`/`LR`/`BT`/`RL`），并盘点运行环境中声明的生图与 VLM/OCR 工具。
- **`scripts/build_layout_plan.py`**：通过 Kahn 拓扑分层（带环路反馈边回退）+ 2 轮重心法（barycenter）降交叉排序，按每层实际节点数与最小间距动态扩展画布（确保任意并行节点数下严格零重叠，并保持目标横竖版方向），生成最小边 ≥1200px 的坐标蓝图 `layout_plan.json`；支持 `--reference-mode dual|blueprint_only|original_only` 动态编译无矛盾生图提示词 `layout_prompt.txt`（双图模式严格分离 `original.png` 视觉风格与 `layout_blueprint.png` 拓扑/箭头蓝图；单图模式用 `blueprint_only` 强制 100% 保留蓝图箭头）。
- **`scripts/render_layout_fallback.py`**：基于纯 `Pillow + Python 标准库`的出版级确定性关系图渲染器（≥1200px），自动匹配中英文字体、继承原图主色板、支持醒目实心三角形箭头、汇聚/分支端点扇形展开、抑制平头 T-bar、双向箭头、防遮挡白底边标签盒，并对跨层边与回边执行包围盒碰撞采样——一旦与中间节点框相交自动外推至画布内无碰撞外侧通道（side lane），优先选择不穿越中间节点的通道。
- **`scripts/verify_g02.py`**：基于纯 `PIL + numpy + scipy`（零 `cv2`）执行硬性定量审计，校验目标方向门控（要求竖版却输出横版直接 `FAIL`）、分辨率下限（≥480px）、非空白占比 `non_bg_ratio`、2px 边缘裁切率 `border_clip_ratio`、视觉连通分量数与原图主色直方图一致性；配合 `SKILL.md` 中的多轮 VLM/OCR 三项硬核查（节点齐全、箭头尖端严格指向 target、版面方向与无文字遮挡，最多 3 轮自愈迭代）。
- **`scripts/write_g02_outputs.py`**：生成结构化 `/app/output/changes.md`（版面变更摘要、完整节点对照表、逐条 `原方向 / 问题 → 修正后方向 (Source → Target)` 箭头校正对照表、定量审计指标与 VLM/OCR 回读说明），支持 `--readback-json` 逐条比对观察端点/方向与计划关系（反向或端点错配立即标 `mismatch_readback` 并返回非零退出码阻止写出 `result.json`，缺观察项如实标 `unverified_missing_readback`，未附回读时标 `planned_from_relations (no visual readback attached)`），并校验 `output_contract` 规定的所有必填文件存在、非空且图像头有效后写出 `allow_nan=False` 的 `/app/output/result.json`。
- **`references/LAYOUT_AND_ARROW_RULES.md`**：沉淀箭头方向无歧义表述模板、横竖版转换防交叉规范、汇聚/分支/抑制/双向/环路边视觉约定与 VLM/OCR 回读核查清单。

## 好效果

我们在本地 Python 3.13 环境（`numpy`, `scipy`, `pillow`, `pytest`，禁用 `cv2` 与 `matplotlib`）中针对 19 项场景与边界条件进行了实际自动化测试（`tests/test_g02.py`）和打包合规检查（`tools/pack_check.py`）：
1. **`G02-R01` 风格端到端验证（横版改竖版 + 反向汇聚箭头校正）**：构造 `1400x800` 横版原图与包含反向汇聚校正边的 TFEE 机制关系图，完整跑通 5 步闭环，输出竖版 `figure.png`（`H > W`）、包含全部节点与校正标记的 `changes.md` 以及契约校验通过的 `result.json`，`verify_g02.py` 返回 `PASS`。
2. **竖版改横版与多 Schema 解析验证**：使用 `900x1400` 竖版原图及 `entities`/`connections`/`from`/`to`/字符串简写混合 schema，正确输出横版 `LR` 分支图并通过定量审计。
3. **环路反馈 + 抑制端头 + 双向箭头 + 中文标签验证**：含 `A -> B -> C -> A` 环路、`D -| B` 抑制边、`B <-> E` 双向边与中文标签，Kahn 环路回退与中文渲染正常完成并通过审计。
4. **方向错误硬拦截验证**：当目标要求竖版但输入横版候选图（或反之）时，`verify_g02.py` 准确返回 `FAIL` 与 `orientation_mismatch`。
5. **契约缺文件拦截验证**：当 `figure.png` 缺失时，`write_g02_outputs.py` 准确抛出 `FileNotFoundError` 阻止产出无效 `result.json`。
6. **双参考图蓝图与提示词契约验证**：验证 `layout_blueprint.png` 最小边 ≥1200px、方向严格合规并通过审计，`layout_prompt.txt` 清晰分离 `original.png`（视觉风格）与 `layout_blueprint.png`（严格拓扑与箭头方向）。
7. **`changes.md` 完整性与损坏图像拦截验证**：验证 `changes.md` 完整包含 `原方向 / 问题` → `修正后方向 (Source → Target)` 对照表与 VLM 回读记录，且当 `figure.png` 为损坏字节流时 `write_g02_outputs.py` 准确拦截报错。
8. **7 节点同行竖排零重叠回归验证**：构造 7 个并行上游节点汇聚至核心节点的竖排图，验证动态扩宽与同步拉高后的画布严格满足 `H > W` 且任意相邻节点框水平净距 ≥30px（零重叠）并通过审计。
9. **单图 `blueprint_only` 提示词无矛盾与 `--readback-json` 证据回归验证**：验证 `blueprint_only` 模式提示词绝不出现“忽略参考图箭头”的矛盾指令；同时验证 `write_g02_outputs.py` 在未附回读时如实标注 `planned_from_relations (no visual readback attached)`、附加 `--readback-json` 时准确写入 VLM 实测节点与箭头方向证据。
10. **左向箭头与中缀标签解析回归验证**：验证 `A ← B`、`C <- D` 正确交换端点，`X --activates--> Y`、`P -inhibits-| Q`、`M <--feedback-- N` 抽取纯净端点与标签/类型且零幽灵节点，不可解析文本写入 `unparsed_relations`。
11. **跨层边绕行中间节点零穿越回归验证**：验证竖排中心链 `A → B → C` 加跨层边 `A → C` 时，`A → C` 自动外推至画布内无碰撞侧通道，采样点 0 个落入 `B` 的带边距包围盒并通过审计。
12. **回读反向箭头强拦截回归验证**：当 `--readback-json` 观察到 `E1` 反向（`B → A` 而计划为 `A → B`）时，`write_g02_outputs.py` 标记 `mismatch_readback(REVERSED: ...)`、缺项标 `unverified_missing_readback`，并返回非零退出码阻止写出 `result.json`。
13. **零 `cv2` 回归与 Harbor 打包校验**：在强制 `sys.modules["cv2"] = None` 下 5 个脚本全部正常加载；`pytest -v` 19/19 全通过；`pack_check.py` 校验 `skill/` 仅含纯 UTF-8 文本文件、零 `__pycache__`/`.pyc`/二进制/符号链接/密钥泄露、`SKILL.md` 少于 220 行且 frontmatter 完整。

14. **括号回读**：正确匹配 `Output (active)`，保留对真实反向读回的拦截。
15. **长标签**：验证原标签超过三行时仍完整保留。
16. **外围正交绕行**：两侧曲线路径均被阻挡时改走层间空隙及外围通道。
17. **空框图识别**：对只有未连线空矩形的图返回失败。包含节点标签和连接的替代布局通过像素门控。
18. **实测文字边界**：Pillow 测量确认 demo 中较长的标题及相邻节点文字都在各自边界内。1200×1536 demo 的边缘墨迹占比由 0.0029 降至 0.0000。

19. **共享边界端口**：跨层绕行与反向反馈共用节点一侧时，按路径进入或离开的方向分开锚点。验证两条路径均保持原方向和中间节点净空，并保留单边居中锚点。

**已知限制**：
- 本次本地验证使用合成位图与 `render_layout_fallback.py` 确定性渲染路径验证闭环，未在本地调用外部付费闭源生图模型或线上 VLM API；实际评测时由平台运行环境根据 `environment/resources.yaml` 调用平台生图与 VLM/OCR 工具。
- 本地绘制中文需要系统可用的 CJK 字体。
- 当关系图节点数极多（如超过 25 个节点且跨层边高度密集）时，静态分层坐标可能仍需依赖平台生图模型或人工微调边标签位置以进一步降低视觉拥挤。
