# EHR 项目交接文档

更新日期：2026-12-13。面向接手项目的研究人员、工程人员及 Codex。

公开版说明：保留设计、历史、聚合结果和交接步骤；不附内部服务器路径、
患者文本、原始评估附件或受限模型资产。内部完整材料由项目维护者按权限提供。
本文更新不改变 v2026.12.01 的代码、配置或验证结论，原标签保持不变。

本文不仅说明如何运行，还说明项目为什么这样设计、经历过哪些调整、哪些
结论有证据，以及哪些方向仍属于探索。本文是项目级交接，不替代具体版本的
运行指南；不包含患者原文、账号密钥或受限模型资产。

## 1. 先读这一页

**项目要做的事**：把医生自由文本记录转成可追溯的结构化医学事件，为后续
统计分析、临床表征及 EHR 建模提供输入。不是只找出病名，还要区分概念是否
存在、被否定、只是怀疑、取决于条件、属于过去，或仅为未来计划；对化验还
需要关联正确的数值、单位、异常状态及测量语境。

**当前能交付的东西**：一个 CPU 上运行的固定抽取流程，结合预训练 MedCAT
概念链接与规则后处理。规则、词典、解析器和运行包装是本项目改进的重点；
不能因为叫 rule-based 就把 MedCAT 这个预训练组件说成纯正则。

**项目发展的主要转折**：早期重视 MIMIC 风格下的结构化抽取；外部反馈暴露
跨机构排版、概念覆盖、实体边界和 assertion 作用域问题；随后补充词典和
局部语义规则、扩展评估、减少 CPU 重复计算，再探索小样本 LLM 审核与规则
反馈。最后选择把可交付的固定版本和未充分验证的自适应实验分开。

**当前最重要的边界**：固定发布版不调用 LLM，不自动调参，不额外跑 adaptive
一遍。小模型有局部纠错证据，但没有证明完整自进化闭环可靠且经济。软件测试
通过不等于外部临床数据 F1 达标。

| 接手时首先确认 | 当前答案 |
| --- | --- |
| 发布仓库 | LabRAI/EHR-CUI-Assertion-Extraction，公开 |
| 默认分支 | release/final-cpu-20261201；不要把旧 main 当成交付入口 |
| 固定版本 | v2026.12.01，2026-12-03 发布 |
| 代码提交 | 7b8ec784cc28b4c358df854f4b80f9c5d5444441 |
| 单一运行入口 | scripts/run_release.py；配置 configs/release.local.json |
| 原始数据与模型 | 接收方本地准备 notes、MedCAT modelpack ZIP、匹配的 CDB |
| 默认长文本行为 | 主 linker 只看每篇前 7,000 字符；全文 chunk 必须显式启用 |
| 当前主要未完成项 | 跨站点独立验证、概念/CUI 覆盖、可靠且经济的小模型复核闭环 |

先读发布版 [HANDOFF.md](HANDOFF.md)，
再按本文理解设计和研究历史。只需要运行的人可直接看本文第 9 节；继续做
研究的人应重点读评估口径、未完成事项和资料索引。

## 2. 项目范围与基本概念

### 2.1 为什么抽取质量重要

结构化数据若漏概念、错误否定、把亲属病史归给患者，或把药物剂量当成化验
值，会污染后续模型的输入分布和监督信号。因此我们的目标不是让输出行数
尽可能多，而是让实体、状态、数值及来源之间的对应关系尽可能正确。

早期讨论采用 visit -> event -> field 来理解结构化 EHR：

    visit：一次就诊或临床记录所属的就诊上下文
      event：某次医学概念出现，例如症状、诊断、药物或检查
        field：概念标识、assertion、类别、数值、单位、测量语境等

这是项目的表示设计背景。当前抽取入口主要输出逐候选记录，不是自动完成
visit 级生成训练的数据产品。概念规范化、严格训练视图和患者级 split 是
后续步骤，不能与本次抽取命令混为一谈。

### 2.2 几个容易混淆的术语

| 术语 | 在本项目中的意思 |
| --- | --- |
| Entity / mention | 原文中特定位置的概念提及，必须保留 span 和 offset |
| Concept / CUI | 规范化医学概念；CUI 特指 UMLS 标识，不等于任意 concept_id |
| MedCAT linker | 基于预训练模型和概念库，为原文位置提供候选概念及上下文信息 |
| CDB / ontology overlay | 使用概念库中的名称、别名及类型做受限词典补充，不是重新训练 MedCAT |
| Assertion status | 这一次提及表达的是 Present、Absent、Possible、Conditional、Hypothetical 或 Historical |
| Experiencer | 概念属于谁，例如患者或亲属；不能仅靠 assertion 解决主体归属 |
| Value bundle | 相关数值、单位、状态和测量语境的组合；数值对不代表整个 bundle 对 |
| Candidate / final row | 流程保留的候选记录；可能带 reject/review 标记，不天然等于可信事实 |
| Refinement | 对抽取、解析、规则或执行方式的改进；它可以是确定性代码，不一定涉及训练 |

### 2.3 与生成模型的关系

项目早期讨论过结构化事件生成、双向 Transformer、mask/denoise 以及下游
概念-状态联合表示。这些是更大研究路线的背景，但当前公开交付是 extraction。
本次没有核验生成模型的训练入口、checkpoint 和最新评测，不应向接手者承诺
已经有一套在此版本中可直接运行的生成模型。后续若恢复生成方向，应单独交接
训练数据构造、模型配置、权重及验证记录。

## 3. 发展历程：为什么从早期方案走到现在

以下日期优先取 Git 提交和已落盘报告；没有确认时间的邮件只按阶段描述。
不能把文件夹命名日期直接当作某次临床验证或会议的发生日期。

| 阶段 | 问题与原始想法 | 实际方向与留下的经验 |
| --- | --- | --- |
| 初期：2026-06 发布 | 先在 MIMIC 风格医生记录中提取概念、状态和测量信息，并能扩大到大量 notes | 形成 MedCAT + schema/规则后处理的流程，加入自动 CPU 运行包装；基础发布为 2f10dcb，部署入口见 6777930 |
| 外部早期反馈 | 外部数据中 entity 与 assertion 明显不足；概念覆盖、精细度和状态判断都需要改进 | 从单一 MIMIC 风格测试转向跨数据源失败分析；不再只用一个汇总 F1 解释所有问题 |
| 2026-07 规则与词典补充 | linker 漏掉概念，或者只保留过宽的片段；否定/条件词影响到错误目标 | 增加 scope-aware assertion、MedCAT-CDB ontology overlay 和 specificity gate；优先保留已有正确候选的上下文 |
| 后续泛化与评估探索 | 开放数据上的 improvement 是否能迁移回医生记录？合成数据是否只是重复规则？ | 引入公开实体数据、临床文本及独立合成/对抗案例；强调真实 notes、患者/模板隔离和标签来源，但并非所有早期评估都达到了这些标准 |
| 2026-09 固定交付 | 对方需要少配置、CPU-only、可以一次跑完的版本 | 发布固定流程与协作入口；同时存在另一条 site-adaptation 分支，它不等于当前默认版本 |
| 2026-10 效率与 numeric patch | 外部反馈小批量运行比旧版慢，数值解析在特定布局下仍失败 | 减少重复正则/词典准备，prefork、batch 和后处理并行；整合受限 numeric-structure parser，保留回退路径 |
| 2026-11 外部附件再核查 | 4CE/CORAL 与 MIMIC 的布局和概念分布不同，仍有明显 coverage 和 AS 差距 | 按上下文、漏概念、时间/计划、否定、歧义和主体六类追踪；区分未生成候选、过滤损失、边界错和 ID 映射问题 |
| 2026-11 大小样本与 CPU LLM | 用规则处理大批数据，用少量本地 LLM 审查帮助寻找共性问题 | 尝试严格/当前/宽层候选、受限参数建议、源文本绑定和小模型复核；发现有效 JSON、参数变化和实际质量收益是三回事 |
| 2026-11 后期调整 | 仅调参数常无额外收益，甚至误改已经正确的状态 | 转向优先审查 cue ownership，并允许证据约束的单条 shadow 修正；小规模有两条额外纠错，但运行不完整，未推广 |
| 2026-12 最终封装 | 需要清楚可用的交付，而不是把所有研究分支混在一起 | v2026.12.01 固定 CPU 交付；独立默认分支，保留旧 main；单一配置、运行指南、版本与验证记录明确 |

早期外部邮件报告 Entity F1 约 0.31-0.35、Assertion Status F1 约 0.18-0.21。
这属于对方当时环境和私有标注集的反馈，不是本地当前版本的可重复基线，
更不能直接与后来的 synthetic 0.9x 分数相减来宣称提升。没有在同一私有集合
上复测的结果，就不能说所有外部问题已解决。

## 4. 外部反馈究竟要求我们解决什么

以下短例为解释既有反馈中的结构问题而编写，不是患者记录摘录，
也不表示已用当前版本对这些说明性例子逐一运行。

| 反馈问题 | 直观例子 | 设计上的处理方式 | 不能误解为 |
| --- | --- | --- | --- |
| 概念覆盖 | 应捕获的药名、缩写或诊断根本没有候选 | 分开查 linker、词典、截断、过滤等环节，受限补充词典匹配和完整文本处理 | 只扩大输出就代表 recall 提升 |
| 边界与概念精细度 | rheumatoid arthritis 不能只剩 arthritis；pancreatic head mass 不能擅自变成 cancer | 优先保留受来源支持的具体 mention，约束边界和候选重叠，单独检查概念 ID | 有解剖词邻接就可以凭空升级疾病类型 |
| 否定作用域 | CV: normal heart sounds; no peripheral edema 中 heart sounds 不应被 no 否定 | 找到 cue 所属的局部目标、分句或并列结构 | 整句有 no 就全部 Absent |
| 条件作用域 | Continue current dialysis; start rescue therapy if unstable | 区分已经继续的治疗与条件触发的备选措施；保留真实 Conditional | 一律把 Conditional 改回 Present |
| 时间和主体 | PMH 内可能是仍在持续的病；Mother 的病不能归给患者 | 时间/计划与 experiencer 分别判断；章节标题只是证据之一 | ontology overlay 本身能解决 family 或 Historical |
| 数值与状态绑定 | 2,034；Ref Range: 12.0-17.0; 15.2；邻近多个 H/L 标签 | 使用原文布局、候选值结构和局部关联；失败时回退，不从参考范围编造结果 | 找到最近一个数字就一定是测量值 |
| 药物与化验混淆 | Naproxen Sodium 220mg 不能变成患者血钠=220 | 保留药物，限制药物内部词片段被当成实际化验；保护独立的真实测量 | 删除所有 Sodium、Potassium 候选 |
| 小批次运行慢 | 少量 notes 的旧版几秒、新版二十多秒 | 拆开模型加载、词典/正则准备、推理、后处理与 I/O；减少固定开销 | 未验证就认定是 CPU 并行没开，或按样本数线性外推所有开销 |

2026-11-10 的外部 PPT 审阅了 164 个问题，其中上下文 32.9%、漏概念 27.4%、
时间/计划 17.1%、否定 16.5%、歧义/完整短语 4.9%、主体 1.2%。这是被审阅
问题的构成，不是全部 notes 的无偏错误率；可以指导优先级，不能直接充当
我们模型在总体数据上的 failure probability。

## 5. 当前发布版的实现

### 5.1 主流程与代码入口

    私有 note JSONL/JSONL.GZ + MedCAT modelpack/CDB
      -> MedCAT 候选链接
      -> 测量数值/状态补充
      -> 受限 ontology 覆盖补充
      -> 局部 assertion 作用域判断
      -> 边界、类别、重复候选与最终规则整理
      -> 带来源和保留/复核/拒绝标记的结构化候选记录

| 层次 | 代码位置（相对发布仓库） | 接手时要理解的职责 |
| --- | --- | --- |
| 单一交付入口 | scripts/run_release.py | 配置/path 检查、计算节点限制、固定 preset、版本与运行记录、防止覆盖已有输出 |
| 流程编排 | scripts/run_final_extraction.py | 串起五个抽取阶段及中间文件，保留统一的运行 manifest |
| CPU 调度与 linker | scripts/run_extraction_auto.py；extract_medcat_candidates_prefork4.py | 按分配 CPU 确定 workers，prefork、batch、流式压缩输出；不是用 BERT 双向注意力来提速 |
| 基础抽取/过滤 | scripts/extract_medcat_candidates.py | 候选、schema 规则、局部证据、基础 AS 和 value 解析 |
| 数值结构解析 | scripts/numeric_structure.py；add_medcat_measurement_overlay.py | 解析受支持的数值布局，并关联单位、状态及测量语境；不明确时保留回退逻辑 |
| 概念覆盖补充 | scripts/add_medcat_cdb_ontology_overlay.py | 基于本地 CDB 的受限名称/别名匹配；add_missing 不覆盖原有有效上下文 |
| Assertion 与末端整理 | scripts/apply_assertion_scope_overlay.py；refine_tracka_candidates.py | 状态作用域、边界、类别、去重及最终决定；canonical note ID 防止跨 note 错配 |
| 长文本 | scripts/note_chunking.py | 显式 chunk 模式下的窗口覆盖、offset 回映和重叠候选处理 |

### 5.2 为什么不是“再训练两个 classifier”

当前发布入口是推理和规则处理，不包含 MedCAT fine-tuning、另行训练的 schema
classifier，或 embedding + XGBoost 的训练/推理替代路径。类别、AS、value
等字段不是由一个额外分类器统一猜出，而是来自 linker/CDB 的信息与各自的
规则解析步骤。历史上讨论过树模型替代规则，但本次交付没有其验证结果。

例如一个明确的说明性片段 Sodium: 146 mmol/L (H)：

1. linker 或词典路径识别原文中的 sodium，并提供候选概念信息。
2. 概念类型和 schema 规则决定按化验相关候选处理。
3. value parser 从原文读取 146、mmol/L 和 H，将数字与高值状态分字段保存。
4. 判断这是患者观测、目标范围、剂量还是其他语境；没有证据的字段不能补造。
5. 最终保留来源位置、标记和可用字段，供后续筛选与审核。

这只是解释各步骤的分工，不是对某个未指定 modelpack 的实际输出承诺。
对于 Na down to 146 after D5 这类简写，不能仅凭下降趋势就断言数值正常、
单位为某值，或把 D5 自动当成同一事件的数值字段。

### 5.3 默认与选项要分开

当前固定默认：legacy context、legacy measurement、long_note_mode=truncate、
每次 linker 输入上限 7,000 字符、无 LLM、无自动 adaptive。

全文链接需显式选择 chunk，窗口 7,000 字符、重叠 1,000 字符；来源和边界
处理虽有软件测试，但并不意味着其临床 F1 与兼容模式相同。代码中存在
mention_v1、local_v1 等选项或支持模块，不代表它们已成为默认或全部通过
独立临床验收。更不能把研究目录内的脚本自动当成公开版本的一部分。

实现上的两项重要约束：

- 原文 span_start/span_end 是字符位置，end-exclusive；原文 offset 与清洗后
  evidence_context 的局部位置不是同一坐标系。不能用文本相同代替出现位置相同。
- 目前 disease overlay 的输出明确使用 SNOMED_CT 命名体系，且对 CDB 类型有
  特定假设。不能只换成一个返回 UMLS ID 的 modelpack，就认为所有 overlay
  和指标会自动兼容。CDB 内变量名叫 cui，也不意味着它就是 UMLS CUI。

## 6. 数据与评估：哪些结果应该怎样理解

### 6.1 为什么引入不同数据

| 数据/评估材料 | 本项目用来检查什么 | 标签与局限 |
| --- | --- | --- |
| MIMIC 自然医生记录 | 原始目标域：真实章节、缩写、长 note、处方和化验结构 | 原始 notes 不是全面抽取 gold；很多本地标签是专项参考或自动/非专家标注 |
| Ada Health Medical Case Report Corpus | 早期跨域实体边界及否定作用域 | 本地报告使用 53 篇、3,595 个 finding/condition；由 modifier 关系构造 Present/Absent 参考，不覆盖全部六类 AS |
| NCBI Disease、BC5CDR 的 disease 视图 | 疾病提及覆盖、边界和精细度 | 可用疾病实体标注；不能当作天然的六类 assertion gold，也不是医生 notes 的替代品 |
| BioRED、MedMentions | 检查词典增益是否仅限少数疾病数据，考验 broader finding/phenotype 视图 | 2026-07 报告分别使用 BioRED dev/test 和 1,000 篇 MedMentions 子集；不同实体类型范围必须对齐 |
| E3C | 临床文本域迁移及其原生 polarity/modality | 与我们六标签 AS 体系不同，不能不加说明地直接合成同一个 assertion F1 |
| MIMIC-style / adversarial / LLM-authored synthetic | 构造有针对性的格式、作用域和罕见语义对照 | 用于诊断和压力测试；不是自然临床数据，也不是外部站点独立成绩 |
| 外部 CLINES/4CE/CORAL 私有测试 | 对方真实环境的可迁移性 | 本地拿不到完整数据；以对方冻结版本、资产和评估口径为准 |

### 6.2 必须分开的指标

- Entity exact F1：边界要求严格；relaxed F1 允许特定重叠匹配，不能替代 exact。
- CUI coverage：命中了多少目标概念，未必对多抽错误概念作 precision 惩罚。
- Supplied/matched-entity AS：给定或已匹配实体上的状态成绩，漏实体可能不进分母。
- Joint span/CUI + AS：实体及状态同时正确才计对，比单独 AS 更贴近完整抽取。
- Numeric accuracy 与 value bundle：数字正确不等于单位、状态、测量语境都正确。
- Output parity / 软件测试：检查实现是否变化或代码是否运行，不提供新的临床 F1。

### 6.3 关键历史证据，不拼成一条虚假的提升曲线

| 证据与阶段 | 已核对的结果 | 正确解释 |
| --- | --- | --- |
| 2026-07-09 case-report、范围对齐的旧 baseline -> scope-aware v2 | AS macro-F1 0.724 -> 0.802；entity exact F1 仍为 0.144 | 更新 AS 规则不能解决实体覆盖问题；只属于当时的 Present/Absent 评价 |
| 2026-07-16 NCBI Disease test | trimmed baseline exact F1 0.486 -> overlay + specificity 0.547 | 是本轮已有处理基础上的比较，不是最早邮件前版本 |
| 同期 BC5CDR Disease test | exact F1 0.541 -> 0.588 | 词典与过滤有局部收益，但不能外推临床 AS |
| 2026-07 MIMIC 内部 high-confidence 审计 | 报告过 AS macro-F1 0.921 | 标签与规则共享 cue family，有循环评估风险，不能当作外部 near-90% 证据 |
| 历史 240 篇 MIMIC-style synthetic 回归 | entity exact F1 0.9143；AS macro-F1 0.9437；value bundle 0.8462 | Synthetic；AS 有其 matched-entity 口径，不是自然 MIMIC 总体成绩 |
| 2026-11、30 位患者的专项自然 note panel | entity F1 58.63% -> 59.61%；joint span+AS 31.43%不变；observed span+number 72.88% -> 75.44% | 非专家参考；受限剂量保护有局部收益，同一确定性规则无需 LLM 也得到相同分数 |
| 2026-11、24 位患者，121 个已标注 supplied mentions | fixed AS micro-F1 76.86% -> scoped 79.34%；宏 F1 69.36% -> 70.62% | 纠正 3 条、未观察到新错；与 no-LLM comparator 相同，不证明 LLM 增益 |
| 2026-11、12 位患者，58 个 supplied mentions 的 review smoke | fixed 47/58；deterministic 50/58；加部分 LLM review 52/58 | 校准集、非专家参考、复核不完整；只能说明有限额外纠错 |
| 2026-12 发布验收 | 58 项测试通过；15,763 条候选的 47,289 次断言比较零差异 | 实现/兼容性证据，不是新全流程临床测试 |

外部 2026-11-10 PPT 对 2026-10-12 版的结果，应单独保存口径：

| 数据 | 每 note 去重 CUI coverage：我们 / 对照 | 共同命中集合 AS accuracy：我们 / 对照 |
| --- | --- | --- |
| 4CE | 32.4% / 40.3% | 77.2% / 88.3%，共同集合分母 600 |
| CORAL | 31.1% / 32.2% | 76.7% / 83.9%，共同集合分母 708 |

对照为该 PPT 的 GENIE + normalization。两指标不是 entity/assertion F1；
该 PPT 没有给出最新 value bundle/Track B 成绩。不能用其他阶段的 numeric
100% 或外部“55/555 修正版”的称呼，替代当前发布版的同口径复测结果。

### 6.4 标签审计留下的经验

生产代码不直接读取 gold，不代表评估一定独立。历史中存在“标签由类似规则
产生，而新规则又按同类 cue 修订”的耦合；2026-11 的来源核查还发现某批旧
MIMIC 参考由 regex/section producer 产生。不要沿用“全部专家 gold”或
“全部独立 LLM gold”的表述。

NCBI/BC5CDR 等早期文献 AS 视图几乎都为 Present，其接近 0.98 的旧分数不能
说明六分类已经很强。测试集一旦用于失败分析和针对性修改，就已经被消耗；
之后仍可用于回归，但需要新的患者及模板隔离集合来评价泛化。

## 7. 效率方面做过什么、没有证明什么

已实现的主要方向：prefork 复用模型初始化、批量 linker 调用、受限正则和
静态 alias 缓存、减少重复搜索/词典加载、按 note 并行后处理、压缩输出。
这是执行与数据流优化，不是把纯规则变成了 XGBoost，也不是从 note 两端
同时扫描就获得 Transformer 的“双向能力”。

| 已记录的配对实验 | 结果 | 注意范围 |
| --- | --- | --- |
| 1,000 篇自然 MIMIC，4 CPU，某轮 CPU 优化 | 353.43 s -> 291.40 s，约 17.55%下降 | 单对实测、相同资产与 7,000 字符 cap；不是所有版本都保证同样加速 |
| 小型 240-note synthetic | 一次 57.70 s -> 62.41 s；反序运行 59.63 s -> 58.40 s | 不支持稳定加速结论，初始化/环境影响明显 |
| 10,000 篇自然 MIMIC，4 CPU，numeric patch 对照 | 3369.00 s -> 3439.77 s，约 2.10%开销 | 补丁是布局覆盖改进，不是一般性加速；该次 peak RSS 约 145 GiB |
| 10K 已抽取候选的受限修正重放 | 1 CPU 下游重放 326.55 s，其中操作 13.31 s | 没有全量重跑 linker，不能当成 10K 端到端时间 |

静态模板缓存不等于缓存了整篇临床预测。冷启动、OS cache、已解压资产、
模型加载、并行度、max_notes、文本 cap、输出量都要记录。早期 1k 到 1M/10M
扩展讨论中的估计，不能在缺少实际 manifest 时写成已测完成。

对方曾报告相对旧版慢五倍；本地配对实验不能自动证明已在对方同硬件、同
notes 上消除这个问题。旧报告中的“某步骤占 75%”也不能永久当作当前比例，
后续必须重新 profile。优先保持完整输出一致性，再讨论可接受的质量/速度权衡。

## 8. 大小样本、宽松抽取和 CPU 小模型：完整思路与实际状态

### 8.1 原始设想是一套闭环，不是两套产品

1. 用固定规则处理大批 notes，保留可追溯的候选和统计。
2. 从严到宽建立候选视图，既看保留的内容，也追踪被丢掉或根本未生成的内容。
3. 每批抽少量随机样本及高风险样本，让本地小模型连同完整 skill 审阅。
4. 从失败中归纳可复用的机制，形成受限参数/规则提案；必要时允许单条证据绑定修正。
5. 用固定参考和不退化检查验收，未通过就保持原结果；通过后再考虑当前批重放和后续批沿用。

两种“大小”不要混淆：大批规则处理 vs 小样本审查，以及严格视图 vs 高召回
宽候选视图。宽层只重新保留已有候选时，并没有解决原始 linker 完全漏掉的实体。
真实私有数据不能外发；早期 GPT/Anthropic 合成数据工作与本地真实 note
审核是两件不同的事。不要在交接文件或 Git 中保存历史 API key。

### 8.2 已走过的几种路线

| 路线 | 学到什么 | 当前定位 |
| --- | --- | --- |
| 让小模型建议 distance/参数 | 参数名、可执行范围、内部真实窗口必须连通；有些初期建议无实际输出效果 | 实验路线，不是默认学习器 |
| 将建议全局应用 | 可能同时纠错和误改；有过把正确 wound care 改成 Hypothetical 的案例 | 不接受无条件全局推广 |
| 按机制局部启用参数 | PRN 等局部机制可以改变实际规则输出，但确定性 comparator 得到相同分数 | 不把规则本身的收益归功于 LLM |
| 从宽候选中恢复/删除记录 | 受限剂量保护局部有效；过宽恢复增加实体或 AS 错误 | 不将所有 broad 候选自动升级为事实 |
| 外部 normalizer 与别名策略 | 关注同名多概念、低分强配、类型约束和缓存失效；有局部策略模块与构造测试 | 不等于已集成附件的完整 SapBERT/FAISS 流程，也未替换默认 linker |
| LLM 直接审查 cue ownership | 允许 keep/relabel/abstain，校验目标 ID、原文证据、旧记录和允许修改字段 | 最新小规模 shadow 试验；未进默认入口 |
| 后台不确定队列、多目标打包、批间反馈 | 有协议/原型与部分同窗口打包，没有完整生产级异步闭环验收 | 后续工程及研究任务 |

本地审核模型为 Ministral-3-8B-Instruct-2512 Q4_K_M，历史试验使用 8 CPU
线程、8,192 上下文、parallel=1，不用 Qwen/GPU。不能直接说 batching 已经
实现了多少倍加速；仍需要真实成本、质量和请求失败率比较。

最新 58-target 试验只有 16 条得到合法决策：14 keep、2 relabel；8 条回复
被拒绝、2 条传输失败、32 条尚未请求。全体 58 条保留在分母中，失败/未审
目标沿用 deterministic 结果；总 reviewer wall time 859.82 s（含启动
34.36 s）。这是“不完整的校准试验有两条额外纠错”，不是已建成的可靠系统。

### 8.3 未来继续时必须保留的安全边界

提案应绑定 note/candidate 身份、原文证据和允许动作；不能让模型自由编造
CUI、数值、单位或修改其他患者记录。完整 skill、合法 JSON 和证据坐标校验
只解决执行契约，不保证医学判断正确。原始输出应保留，修改先写 shadow。
风险分数尚未校准时只能叫排序启发式，不能声称是真实错误概率。

只有 extraction result、没有可靠标签时，可以发现结构缺陷和提出可疑案例，
但不能凭小模型自评声称 F1 提高，或保证适应私有测试集后不退化。

## 9. 接收方如何开始运行

仓库：https://github.com/LabRAI/EHR-CUI-Assertion-Extraction

    git clone --branch v2026.12.01 --single-branch https://github.com/LabRAI/EHR-CUI-Assertion-Extraction.git
    cd EHR-CUI-Assertion-Extraction
    python3.10 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    cp configs/release.example.json configs/release.local.json

安装、测试、模型推理和数据处理遵守站点计算节点规则，不能在 login 节点
运行这些计算任务。配置只需先准备 notes、modelpack、cdb_path、output_root；
相对路径相对配置文件目录，workers=0 自动跟随分配 CPU，max_notes=0 表示
处理提供的全部有效 notes。

    .venv/bin/python scripts/run_release.py --config configs/release.local.json --check-config
    sbatch slurm/templates/run_release.sbatch

check-config 只检查配置与路径，不读取 notes 或加载模型，也不证明资产兼容。
SLURM account/partition/QoS 按接收方环境填写。模板 4 CPU / 68 GB 不是通用
资源保证；输出目录需全新且在仓库外。公开仓库不提供受限 modelpack/CDB。

核心输出：

    <output_root>/variant_final/05_final/medcat_candidates.jsonl.gz
    <output_root>/variant_final/final_pipeline_manifest.json
    <output_root>/release_run.json

reject_candidate 不应算保留实体，review_candidate 应单列。化验记录的
not_applicable 不是第七类疾病 AS；numeric_value、unit、value_status 和
measurement_context 要联合解释。先按原文核对小批结果，再扩大规模。

运行本地抽取不需要 UMLS API key；获取和使用模型/术语资产的权限是另一件事。
需要 UMLS CUI 时使用合规且版本匹配的本地 crosswalk，不要把 SNOMED ID
直接与 gold CUI 比较。输入数据、输出候选、LLM 请求、日志、CDB、模型和
密钥都不应上传到公开仓库。

## 10. 代码、数据与文档在哪里

公开仓库提供固定发布版；内部研究目录、原始评估附件及实验产物没有随本文件公开。

| 内容 | 公开入口或获取方式 |
| --- | --- |
| 固定运行版本 | v2026.12.01；代码提交见第 1 节 |
| 运行交接 | [HANDOFF.md](HANDOFF.md) |
| 实现说明 | [docs/pipeline.md](docs/pipeline.md) |
| 版本与默认配置契约 | [RELEASE.json](RELEASE.json) |
| 软件验收与结果边界 | [docs/release_validation.md](docs/release_validation.md) |
| CPU 效率证据 | [docs/cpu_efficiency.md](docs/cpu_efficiency.md) |
| 数值结构解析 | [docs/numeric_structures.md](docs/numeric_structures.md) |
| 开发者继续工作 | [docs/maintainer_handoff.md](docs/maintainer_handoff.md) |
| 数据及模型权限 | [docs/data_and_license.md](docs/data_and_license.md) |
| 历史研究状态、原始报告、实验 manifest | 按权限向项目维护者索取；不是公开包内容 |

截至 2026-12-13，重复软件验收已完成：58 项测试通过、47,289 次断言比较
零差异。它不是第二次独立临床验证，也不能把两次重复比较相加当成更大的独立样本。

研究工作目录的 HEAD 不能代表所有实验源码；内部复现必须锁定每个 run 的
冻结源码、参数、数据和资产 manifest。不要把旧分支的 adaptive 接口直接合并到
固定交付默认流程。实验只在计算节点运行，数据及日志保存在接收方批准的私有
存储中。接收内部材料前确认使用权限；打开 held-out 内容前检查其使用历史。

## 11. 接手后的优先级与验收标准

| 优先级 | 应做的事 | 结束条件 |
| --- | --- | --- |
| P0：接通交付 | 固定 tag、资产和命名体系，在计算节点跑对方小批 notes | 运行成功、输出/来源/保留标记可解释；不是只看进程 exit 0 |
| P1：补齐可信评估 | 冻结自然 notes 的独立参考，分患者及模板；按六类错误建立台账 | 说明 labels 来源、分母、版本和匹配口径，避免用内部弱标注冒充专家 gold |
| P2：优先 scope 与漏实体 | 区分未链接、被过滤、边界错、ID 映射错；检查 PRN/否定归属 | 同样本报告新纠错、新错误、exact/relaxed 与 joint 结果，不能只给聚合变化 |
| P3：继续小模型时先修可靠性 | 处理 timeout、无效回复、未审覆盖，保护原始输出与预算 | 请求完成率和真实 CPU 成本可接受，再进入新患者/模板测试 |
| P4：证明 LLM 的额外价值 | 固定规则 vs 确定性修正 vs 风险选样 LLM vs 等预算随机 LLM | 增益超过相同确定性策略，报告全部失败/弃权和误改，而非只评分已改对的案例 |
| P5：完整闭环与扩展任务 | 通过后才测试连续多批沿用、后台队列、首批校准和下游表示学习 | 真实端到端质量/成本对照及回滚验证，不把计划当实现 |

数值布局、稳定 ID、原文截断等确定性问题应先用可测试的工程修正处理。
小模型优先用于需要关系理解的 cue ownership，而不是昂贵地重做机械格式清洗。
目标疾病/CUI，如 RA，要单列命名体系和目标 recall，不能用 overall span F1
替代某个研究目标是否恢复。

和 Zebin/外部评估方重新对接时，先确认四件事：代码/tag 与 modelpack/CDB；
实体及六类 AS 的标注政策；coverage/AS/value 指标和各自分母；同硬件下完整
计时范围。请对方优先返回合规的聚合错误分布与版本信息，不要求外传私有 notes。

## 12. 关键证据索引与交接完成清单

以下是本文核对的主要材料。除发布版文件外，其余为内部资料索引，未随公开
仓库提供；可按权限向维护者索取。旧报告中的 current/final 只对其当时版本有效：

- 发布版：HANDOFF.md、RELEASE.json、docs/release_validation.md、docs/cpu_efficiency.md、docs/numeric_structures.md。
- 最早公开对照：open_benchmark_20260709/reports/remedy_plan_and_results.md。
- 词典与实体泛化：open_benchmark_20260713/reports/general_design_remedy_results.md；open_benchmark_20260716/reports/independent_dataset_evaluation_summary.md。
- 评估耦合审计：assertion_leakage_audit_20260723/reports/assertion_f1_leakage_overfit_audit.md。
- 外部附件口径与需求：EHR_further_revision/ATTACHMENT_REVIEW_20261112.md、BOSS_EMAIL_REQUIREMENTS_AUDIT_20261112.md。
- 研究近况：EHR_further_revision/LATEST_RESULTS.md、SCOPED_PARAMETER_RESULTS.md、SCOPED_FAILURE_ANALYSIS.md、SELECTIVE_REVIEW_PRIORITY_PLAN.md。
- 版本与机器交接：EHR_further_revision/RELEASE_DELIVERY_20261203.md；具体实验以经授权的内部 summary/manifest 为准。

接手者应能回答：

- [ ] 我知道固定发布版本与研究版本分别在哪里，不会默认运行 adaptive/LLM。
- [ ] 我能解释一条输出来自哪篇 note、哪个位置、哪个术语命名体系，以及为什么被保留/拒绝。
- [ ] 我知道哪些结果是 synthetic、弱参考、非专家标注、外部报告或软件测试。
- [ ] 我能锁定原始基线的源码、资产和评价口径，不会把后续改过的版本误叫 original。
- [ ] 我知道原始数据和模型的获取权限，且不会把临床文本、候选和密钥外传。
- [ ] 我清楚下一步的失败分布、对照设计和验收门槛，而不是只继续增加规则或 LLM 调用。

**交接结论**：已经交付了可维护的固定 CPU 抽取版本，做过多轮真实问题驱动的
改进与可复核的软件/专项实验；但跨站点临床效果、概念覆盖及高效自适应审核
仍需要独立证据。接手工作的重点是沿用可追溯的方法继续验证，而不是把所有
历史尝试包装成已经完成的功能。
