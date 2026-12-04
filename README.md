# CUGB Period 2：科研绘图与学术汇报 Skills

本仓库包含中国地质大学（北京）分站赛第二期 9 道题的独立 Skill 工作副本。每个题目目录均可单独复制为 `/skills/weekly-skill`，目录根路径包含 `SKILL.md`、`USAGE.md`、运行脚本、接口模式和明确标注的合成示例。

这些作品不包含组织方正式案例、白板、预生成正式答案或 benchmark 分数。示例仅用于说明接口和进行本地回归测试，不能作为正式案例材料。

## 题目与作品

| 序号 | 原题 | Challenge ID | 作品目录 | 核心能力 |
|---|---|---|---|---|
| 1 | 科研示意图生成与编辑 | `challenge-98e5a474` | `01-source-bound-schematics/` | 来源约束的实体—关系台账、分层 SVG、按 ID 保真编辑、真实导出检查 |
| 2 | 科研数据图表生成与编辑 | `challenge-1bd90d8a` | `02-source-value-charts/` | 单元格到图元映射、折线/散点/柱状图、缺失值与图例校验、数据更新重绘 |
| 3 | 生物机制图与通路图 | `challenge-83d4f050` | `03-biological-pathway-figures/` | 区室与膜定位、复合物成员关系、激活/抑制/结合/修饰/转运语义、直接证据与推断分离 |
| 4 | 实验装置与技术路线图 | `challenge-9034312d` | `04-apparatus-route-diagrams/` | 部件—端口—连接拓扑、材料/能量/信息/步骤流、阶段/分支/反馈、保真编辑 |
| 5 | Graphical Abstract（图形摘要） | `graphical-abstract-7030fff2` | `05-graphical-abstract-studio/` | 单一主线、问题—方法—结果—结论序列、观察与 proposed mechanism 区分、小尺寸检查 |
| 6 | 论文转学术 PPT | `ppt-c7b80f0d` | `06-paper-to-academic-slides/` | 论文主线重构、逐页证据定位、讲稿备注、真实模板继承、可编辑 PPTX 与逐页渲染 |
| 7 | 学术 PPT 生成与编辑 | `ppt-6ad93034` | `07-academic-slide-editor/` | 固定受众/时长/页数、稳定 slide/shape ID、多轮编辑前置条件、版本保留与回滚 |
| 8 | 学术汇报内容组织 | `challenge-20870c35` | `08-audience-centered-talks/` | 受众与报告目标驱动叙事、时间分配、非重复备注、来源约束问答与备份页映射 |
| 9 | 学术 PPT 模板与格式适配 | `ppt-710fbc72` | `09-academic-template-adapter/` | 真实母版/版式/占位符/主题继承、整册适配、OOXML 指纹、旧样式残留与渲染检查 |

## 独立使用

1. 阅读目标目录中的 `USAGE.md`，确认依赖、输入模式、字体与导出策略、限制和失败处理。
2. 将该目录的全部内容复制到运行环境的 `/skills/weekly-skill/`。不要在多个作品目录之间建立依赖。
3. 按实际 `/input/case.json`、`/input/task.md` 和 `environment/resources.yaml` 执行。中间文件写入 `/app/work`，实际交付写入 `/app/output`。
4. 尽早生成保留原始 `case_id` 和全部 `output_contract` 字段的诚实 partial `result.json`，随后随真实进展更新。
5. 图稿交付原生可编辑 SVG 及真实 PNG/PDF；演示稿交付可编辑 PPTX、真实 PDF 和逐页 PNG。工具不可用或来源不足时保留部分结果并明确限制。
6. 完成科学内容、来源映射和每张渲染预览的 Agent 复核。脚本通过不能替代科学判断或视觉检查。

## 本地验证范围

- 9 个提交目录均通过 UTF-8、文件数量/体积、受限 frontmatter、Python 语法、JSON/CSV 和机器路径泄漏审计。
- 16 个运行脚本的 `--help` 入口均通过主控冒烟测试。
- 各作品均使用合成输入进行了生成、编辑或有意义的失败路径测试；测试产物不进入作品目录。
- 图稿类已实际生成并检查合成 SVG/PNG/PDF；PPT 类已生成可编辑 PPTX，并在本地可用时使用 PowerPoint 导出 PDF 和逐页 PNG。
- 第 9 题的含图片整套适配稿未能在本机成功渲染；其无图片诊断渲染和预览失败路径已测试，但不能据此宣称含图片版本通过完整渲染验证。
- 当前环境未提供组织方正式案例或 Official DeepSeek Harness，因此未执行正式案例对照，也不声明任何平台分数。

详细命令、接口和各工具自身限制以每个目录的 `USAGE.md` 为准。
