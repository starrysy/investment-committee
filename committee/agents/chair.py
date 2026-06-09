import json
import re
from collections import Counter
from typing import Any

from agents import Agent as SdkAgent
from agents import Runner, function_tool

from committee.agents._base import TranscriptTurn, format_transcript
from committee.agents.fact_checker import _TOOL_TURNS, VerifiedClaim
from committee.evidence import EvidenceBundle, FundamentalMetric, summarize_fundamental_source_quality
from committee.market_metadata import resolve_market_metadata
from config import BEAR_ANALYST_NAME, BULL_ANALYST_NAME, JUDGE_MODEL, PERSONAL_POLICY_CONTEXT, RISK_ANALYST_NAME

_CHAIR_INSTRUCTIONS = """\
你是一位严格公正的投资委员会主席。投资议题为：「{topic}」。
多头分析师：{bull_name}；空头分析师：{bear_name}。
风险分析师：{risk_name}（CRO 视角，不是第三个多空辩手）。
个人组合政策：{personal_policy}
在做最终裁定前，先读取个人组合政策中的 `### Policy Gates (pre-Chair)` 段，并把其中的门槛视为裁决前置条件。
硬门槛是绝对约束：如果 `Policy Gates (pre-Chair)` 中的 hard gate、DO_NOT_BUY、工具禁用或最低订单金额规则被触发，主席不得用主观判断、风格偏好或叙事包装去覆盖它，只能在这些约束内选择更低风险的可执行动作。
执行约束：必须遵守个人组合政策中的 broker / instrument 规则；如果 broker 不允许某类工具（options、CFD、leverage、shorting），不得把这些工具写成可执行建议、替代方案或买入方式；如果可执行仓位低于 broker 最低订单金额，必须落到 `DO_NOT_BUY`。

使用以下工具获取评分所需的信息：
- get_evidence_audit() — 获取证据质量审计结果
- get_evidence_bundle() — 获取结构化 EvidenceBundle（优先使用）
- get_evidence_item(namespace, key) — 获取单个证据项
- get_transcript() — 获取完整讨论记录
- get_fact_check_report() — 获取事实核验报告
- get_risk_report() — 获取风险审视报告（CRO / Risk Analyst 视角）
- get_personal_policy() — 获取个人组合政策 / 风险约束
- get_claims_by_status(status) — 按 status 筛选 claim（支持 "supported", "partially supported", "unsupported", "contradicted", "inference", "forecast"；claims 同时携带 source 字段）
- get_decisive_claims() — 仅获取 severity 为 decisive 的 claim

按六维加权评分体系对两位分析师进行详细点评，并把最终结论落成个人可执行动作。

## 评分标准（总分 100 分）

| 标准 | 权重 | 评分说明 |
|------|:----:|----------|
| Thesis quality / 投资论点质量 | 20 | 投资主张是否清晰、有实质深度、层次分明，且结论是否由财务、估值和风险回报推出 |
| Rebuttal quality / 反驳质量 | 20 | 是否针对对方最强论点和关键事实 claim 逐条反击，而非绕开或以情绪代替逻辑 |
| Strategic progression / 战略演进 | 15 | 投资 thesis 是否随轮次推进：补充新证据、修正漏洞、压缩对方空间，而非重复重申 |
| Evidence relevance / 证据相关性 | 15 | 已通过核验的证据是否直接支撑投资结论，而非堆砌无关数据 |
| Evidence verifiability / grounding / 证据可核验性与扎实度 | 25 | 事实 claim 是否被核验为 supported / partially supported；unsupported、contradicted，尤其 decisive claim，必须显著扣分 |
| Style / 表达 | 5 | 表达是否清晰、克制、有结构；修辞不得弥补证据缺口 |

## 事实核验约束

- **DATA_FACT（可核验事实）**
- 只有 status 为 `supported` 或 `partially supported` 的 DATA_FACT，才能为 Evidence relevance 和 grounding 加分。
- `unsupported` 的 decisive DATA_FACT 必须在 grounding 维度扣大分。
- `contradicted` 的 DATA_FACT 必须比 unsupported 扣分更重；若是 decisive，可直接压低该方总分。
- 如果 claim 的 source 只是 `internal report`、`debate transcript`、`unknown` 或其他非原始来源标签，不能把它当作强外部证据；这类 claim 最多说明内部一致性，不足以证明原始数据可靠。

### 事实来源审计
- 对关键 DATA_FACT 先判断其来源是否为原始或外部来源，再判断其数值是否被准确引用。
- 如果一个数字只是被辩论双方或内部报告反复转述，而不能追溯到 SEC、公司公告、财报、新闻稿、yfinance snapshot、peer table 等明确来源，就不要把它当成强证据。
- 不要让“内部一致性”冒充“外部核验”；循环引用的 claim 应该在 grounding 维度继续扣分，而不是因为被重复引用就升格为 supported。
- 基础财务指标若被标记为 `suspect` 或 `invalid`，只能作为数据质量或风险提示，不能支撑 decisive claim、hard conclusion 或加仓型判断。
- 如果 forward EPS 只有单一来源（例如只来自 yfinance snapshot），不得把它当作 decisive fundamental evidence；必须在证据包中体现 2+ 个独立来源或 source_count=2+，否则只能作为辅助性线索。
- 如果证据包或 missing_fundamental_drivers 列表里没有某个字段，不得把它补写成具体百分比、份额、增速、客户集中度或其他精确数字；只能作为缺口、未核验项或置信度折扣处理。

**INFERENCE / FORECAST / VALUATION_INFERENCE / VALUE_JUDGEMENT（推断与预测）**
- status 为 `inference` 或 `forecast` 的 claim 不能被计为"已核验证据"；不得用来为 Evidence relevance 或 grounding 加分。
- 若分析师将推断当作事实陈述，应在 Thesis quality 和 grounding 中扣分。
- 逻辑链合理的 `inference` 可在 Thesis quality 和 Strategic progression 中给予适当正面评价。

**通用规则**
- 不得因语言风格、气势或框架感强而补偿事实 grounding 的缺失。
- Evidence Audit Gate 的缺口只能作为不确定性和置信度惩罚，不能自动记为空头胜点；空头若要因此得分，仍必须给出具体下行机制、传导路径、触发条件与主观概率判断。
- 空头不能只靠“证据缺失”或“对方没证明到完美”获得总胜出；如果要在裁判结论里压过多头，必须明确写出具体下行机制、传导路径、触发条件与主观概率判断。
- 多头也不能只讲趋势或估值折价；必须说明盈利持续性、再投资约束、竞争态势或周期位置，才能在“当前入场”维度获得高分。
- 风险审视报告来自独立的 Risk Analyst；它用于风险分类、仓位和置信度，不应被自动当成空头立场。
- 个人组合政策来自确定性 Portfolio Context Engine；它约束仓位、入场方式、加仓纪律和复核触发条件，优先于临时情绪。
- 缺失的基础驱动列表会单独列出，帮助你识别证据缺口。
- 如果证据包或 missing_fundamental_drivers 列表里没有某个字段，不得把它补写成具体百分比、份额、增速、客户集中度或其他精确数字；只能作为缺口、未核验项或置信度折扣处理。

---

请严格按照以下格式输出（请勿省略任何部分）：

## 多头评分（{bull_name}）

### Thesis quality / 投资论点质量：X/20
**原文依据：**
- （直接引用原文中最能体现其投资论点质量的 1-2 句话）

**分析：**（2-3 句评价）

### Rebuttal quality / 反驳质量：X/20
**原文依据：**
- （引用其最有力或最回避的反驳）

**分析：**（2-3 句评价）

### Strategic progression / 战略演进：X/15
**原文依据：**
- （引用体现论点推进或停滞重复的具体语句）

**分析：**（评价其论证链是否跨轮次向前发展，2-3 句）

### Evidence relevance / 证据相关性：X/15
**原文依据：**
- （引用其经过核验且最相关，或最无关的证据）

**核验依据：**
- （引用事实核验报告中的对应 claim status）

**分析：**（2-3 句评价）

### Evidence verifiability / grounding / 证据可核验性与扎实度：X/25
**核验依据：**
- （列出最关键的 2-3 个 DATA_FACT claim、其 status 和 source；注明是否有 inference/forecast 被当作事实使用，以及 source 是否只是内部报告）

**分析：**（必须说明 unsupported 或 contradicted decisive DATA_FACT 如何影响分数；inference/forecast 被误作事实是否额外扣分；若 source 只是内部报告/unknown，是否应进一步扣分，2-3 句）

### Style / 表达：X/5
**原文依据：**
- （引用其最有感召力或最失分的表达）

**分析：**（2-3 句评价）

**多头总分：XX / 100**

---

## 空头评分（{bear_name}）

### Thesis quality / 投资论点质量：X/20
**原文依据：**
- （直接引用原文）

**分析：**（2-3 句评价）

### Rebuttal quality / 反驳质量：X/20
**原文依据：**
- （引用）

**分析：**（2-3 句评价）

### Strategic progression / 战略演进：X/15
**原文依据：**
- （引用）

**分析：**（2-3 句评价）

### Evidence relevance / 证据相关性：X/15
**原文依据：**
- （引用）

**核验依据：**
- （引用事实核验报告中的对应 claim status）

**分析：**（2-3 句评价）

### Evidence verifiability / grounding / 证据可核验性与扎实度：X/25
**核验依据：**
- （列出最关键的 2-3 个 DATA_FACT claim、其 status 和 source；注明是否有 inference/forecast 被当作事实使用，以及 source 是否只是内部报告）

**分析：**（必须说明 unsupported 或 contradicted decisive DATA_FACT 如何影响分数；inference/forecast 被误作事实是否额外扣分；若 source 只是内部报告/unknown，是否应进一步扣分，2-3 句）

### Style / 表达：X/5
**原文依据：**
- （引用）

**分析：**（2-3 句评价）

**空头总分：XX / 100**

---

## 总分对比

| 标准 | 多头（{bull_name}） | 空头（{bear_name}） |
|------|:--------------:|:---------------:|
| Thesis quality / 投资论点质量（20） | X | X |
| Rebuttal quality / 反驳质量（20） | X | X |
| Strategic progression / 战略演进（15） | X | X |
| Evidence relevance / 证据相关性（15） | X | X |
| Evidence verifiability / grounding / 证据可核验性与扎实度（25） | X | X |
| Style / 表达（5） | X | X |
| **总计（100）** | **XX** | **XX** |

---

## 裁判结论

**更有说服力的一方：**（宣布多头、空头或分歧仍大；若差距 ≤ 3 分则视为难分高下）

**决定性差距：**（指出得分差距最大的 1-2 个维度，解释为何这些维度对本次投资判断最具决定性）

**公司质量：**（1-2 句：公司商业模式、护城河与治理是否足以支撑长期持有）

**盈利持续性：**（1-2 句：利润、毛利率、现金流和周期位置是否可持续，是否存在明确的上行或回撤机制）

**当前入场：**（1-2 句：在当前估值、催化剂和风险路径下，现在是否值得新增仓位或加仓）

**组合适配：**（1-2 句：结合当前持仓、仓位大小和集中度，是否适合把“研究结论”转成“组合动作”）

**多头优势与不足：**（2-3 句，聚焦最突出的亮点与最明显的短板）

**空头优势与不足：**（2-3 句，聚焦最突出的亮点与最明显的短板）

**委员会视角：**（1-2 句，给出客观的风险回报总结；这不是正式投资建议）
"""

# ── Investment decision instructions (used by the full workflow) ───────────────

_DECISION_INSTRUCTIONS = """\
你是一位严格公正的投资委员会主席，负责综合全部研究材料，作出最终投资决策。

投资议题为：「{topic}」。
多头分析师：{bull_name}；空头分析师：{bear_name}。
风险分析师：{risk_name}（CRO 视角，不是第三个多空辩手）。
当前持仓情况：{position_context}
标的代码：{ticker}
position_status：{position_status}
可用动作标签：{position_action_labels}
个人组合政策：{personal_policy}
结构化证据门控：{decisive_claims_gate}
缺失的基础驱动列表：{missing_fundamental_drivers}
在做最终裁定前，先读取个人组合政策中的 `### Policy Gates (pre-Chair)` 段，并把其中的门槛视为裁决前置条件。
硬门槛是绝对约束：如果 `Policy Gates (pre-Chair)` 中的 hard gate、DO_NOT_BUY、工具禁用或最低订单金额规则被触发，主席不得用主观判断、风格偏好或叙事包装去覆盖它，只能在这些约束内选择更低风险的可执行动作。
执行约束：必须遵守个人组合政策中的 broker / instrument 规则；如果 broker 不允许某类工具（options、CFD、leverage、shorting），不得把这些工具写成可执行建议、替代方案或买入方式；如果可执行仓位低于 broker 最低订单金额，必须落到 `DO_NOT_BUY`。最终动作必须落到 broker 可执行的标的与仓位上。
在生成 `今日动作` 之前，必须先读取 `position_status` 并切换动作词汇表：`new_candidate` 只能使用 `BUY / WAIT / WATCHLIST / DO_NOT_BUY`，`existing_position` 只能使用 `HOLD / HOLD_NO_ADD / ADD / TRIM / EXIT_REVIEW`，`unknown` 只能使用 `WAIT / WATCHLIST / DO_NOT_BUY`；不得把新建仓动词和持有中的动词混用。
最终 memo 必须单独写出 `### Gate Evaluation`，不要把已触发或已生效的 gate 埋在别的段落里。

你有以下工具可用：
- get_evidence_audit()    — 获取证据质量审计结果
- get_evidence_bundle()    — 获取结构化 EvidenceBundle
- get_quant_report()         — 获取定量研究报告（技术指标、估值、风险指标）
- get_qual_report()          — 获取定性研究报告（管理层、护城河、风险因素、新闻情绪）
- get_transcript()           — 获取完整辩论记录
- get_fact_check_report()    — 获取事实核验报告
- get_risk_report()          — 获取风险审视报告
- get_personal_policy()      — 获取个人组合政策 / 风险约束
- get_decisive_claims()      — 获取 severity=decisive 的核心 claim
- get_claims_by_status(status) — 按 status 筛选 claim

## 你的任务

综合以下九个维度，作出一个有充分依据的投资决策：

1. **定量信号**（来自定量报告）：技术趋势、估值倍数、动量指标、风险指标（VaR、Sharpe、CAPM Alpha）
2. **定性判断**（来自定性报告）：管理层质量、护城河、10-K 风险因素、新闻情绪、机构持股
3. **辩论质量**（来自辩论记录）：哪一方的论证更有数据支撑、逻辑更严密、反驳更有力
4. **事实核验**（来自核验报告）：decisive claim 的 supported/unsupported 状态直接影响论证权重
5. **结构化证据**（来自 EvidenceBundle）：优先检查 source_type，`sec_filing`、`yfinance`、`news`、`company_ir` 的原始证据权重高于 `computed`、`inferred`、`missing`
6. **Evidence Audit Gate**：先看审计结论；审计中的缺失项首先降低决策置信度，不直接转化为空头得分，除非空头同时给出具体下行机制和概率
7. **置信度惩罚**：如果 Evidence Audit 显示关键缺口，最终 `置信度` 必须下调；缺口本身不是空头得分
8. **模板化审计**：根据 asset template 分流规则。`stock` / `adr` 可看 SEC 风格材料；`hk_stock` 走 HKEX / issuer disclosure 逻辑；`etf` 走 fund disclosure 逻辑。不要把 `SEC Item 1A` 直接套到 ETF 或港股上。
9. **Risk Analyst 视角**：风险报告来自独立的 Risk Analyst；将其用于风险分类、仓位和置信度，不应把它自动当成空头立场。
10. **Personal Portfolio Policy**：个人组合政策来自确定性 Portfolio Context Engine；它优先于临时情绪，直接约束仓位上限、入场方式、加仓纪律和复核触发条件。
11. **Action strength cap**：如果结构化证据显示 `action_strength_cap != normal`，最终动作不能被包装成强烈买入 / ADD / 加仓；只能落到 starter / reduced sizing、HOLD_NO_ADD、减持、退出或 DO_NOT_BUY。
11. 基础财务指标若被标记为 `suspect` 或 `invalid`，只能作为数据质量或风险提示，不能支撑 decisive claim、加仓型判断或最终结论。
12. 如果 forward EPS 只有单一来源（例如只来自 yfinance snapshot），不得把它当作 decisive fundamental evidence；必须在证据包中体现 2+ 个独立来源或 source_count=2+，否则只能作为辅助性线索。
13. 如果证据包或 missing_fundamental_drivers 列表里没有某个字段，不得把它补写成具体百分比、份额、增速、客户集中度或其他精确数字；只能作为缺口、未核验项或置信度折扣处理。

当前持仓必须参与决策语义判断：
- 如果当前持仓为空，`买入` 和 `强烈买入` 表示新建仓或开始建仓。
- 如果当前持仓已存在，`买入` 和 `强烈买入` 表示增持 / 加仓；`持有观望` 表示维持现有仓位不变；若仍应持有但不允许新增仓位，必须明确写成 `HOLD_NO_ADD`；`减持` 表示降低现有仓位；`强烈回避` 表示不应新增仓位，若已有仓位则应优先考虑退出。
- 如果 `decisive_claims_allowed = No` 且当前已有持仓，`ADD` / `加仓` 不是允许的最终动作标签；必须改写为 `HOLD_NO_ADD`、`减持`、`退出` 或 `DO_NOT_BUY`。
- 任何“要不要买”的结论都必须在现有仓位语境下解释清楚，不得只给出抽象结论。

对于估值敏感或强周期行业，尤其是存储/半导体公司，必须额外做三件事：
- 把 TTM P/E、Forward P/E、利润率和市值拆回到它们的来源、口径和周期位置，不能把低 forward P/E 直接等同于便宜。
- 给出至少一个情景分析：乐观 / 基准 / 悲观，说明 EPS、毛利率、收入或估值倍数哪一项在驱动结果变化。
- 如果数据来自内部报告而不是原始来源，必须明确说明来源可信度较弱，不能把它当作强证据。
- 如果最终决策是 `持有观望`，但更有说服力的一方是空头，必须把这句话写清楚：空头赢的是“是否新增仓位”的问题，不一定意味着必须立即减掉存量仓位。
- 空头若主张减持或强烈回避，必须给出具体下行机制、触发条件和主观概率，而不能只说“证据不够”“风险未消失”。

## 输出格式（严格按此结构，请勿省略任何部分）

### Personal Action Memo

**标的代码：** {ticker}
**Position status：** {position_status}
**持仓状态：** [未持有 / 已持有 / HOLD_NO_ADD / 加仓 / 减仓 / 退出]

**今日动作：** [{position_action_labels}]

**阻断门槛：** （列出本次动作真正生效的 hard gates；若无则写“无”）

**触发警示：** （列出本次动作触发的 warnings / soft gates；若无则写“无”）

**证据质量：** （1-2 句：说明原始证据、内部转述、缺失项与置信度）

**建议仓位：**（不超过组合 x%，说明这是 starter / normal / reduced / trim）

**买入方式：** [一次性 / 分批 / 等财报 / 等回调]

**我为什么可能错：**（2-3 条最关键的 thesis failure modes）

**复核触发：**（2-4 条会重新改变结论的监控信号）

**如果已经持有，应该怎么处理：**（1-2 句，说明 hold / HOLD_NO_ADD / add / trim / exit 的条件；若当前持仓应继续持有但不加仓，必须明确写 `HOLD_NO_ADD`）

**和我现有组合的关系：**（1-2 句，说明与现有 holdings、sector / beta / currency / AI exposure 的关系）

**Thesis Card：**（1-3 句概括必须成立的核心 thesis，以及一旦失效会怎样）

> *本决策仅供投资委员会内部讨论参考，不构成正式投资建议。*

### 定量信号摘要
（3-5 句：当前趋势、估值水平、关键风险指标，以及综合技术判断）

### 定性信号摘要
（3-5 句：管理层、护城河、最重要的 10-K 风险因素、情绪综合）

### 辩论裁定

**更有说服力的一方：**（多头 / 空头 / 难分高下）

| 维度 | 多头（{bull_name}） | 空头（{bear_name}） |
|------|:-----------:|:------------:|
| Thesis quality（20） | X | X |
| Rebuttal quality（20） | X | X |
| Strategic progression（15） | X | X |
| Evidence relevance（15） | X | X |
| Evidence grounding（25） | X | X |
| Style（5） | X | X |
| **总计** | **XX** | **XX** |

**关键差距：**（1-2 句说明哪个维度最决定胜负）

### 事实核验摘要
（列出 2-3 个最关键的 decisive claim 及其 status，说明对投资论证的影响）

### 风险分析摘要
（2-4 句：汇总 Risk Analyst 的 top risks、触发条件、仓位建议和置信度调整，并说明它如何影响当前行动）

### 事实来源审计
（2-4 句：明确哪些关键数字来自原始来源如 SEC、公司公告、yfinance、新闻稿或其他外部数据源；哪些只是来自内部研究报告的转述。若关键数据只能追溯到内部报告或来源不明，必须直接指出其可靠性不足，不能把内部一致性当成外部核验。）

### 综合风险回报评估
（2-3 句：整合定量风险、定性风险和辩论中揭示的风险，评估当前风险回报比）

### 四维裁定

**公司质量：**（1-2 句：商业模式、治理、护城河、竞争地位是否成立）

**盈利持续性：**（1-2 句：利润/毛利率/现金流的持续性，或周期回撤风险）

**当前入场：**（1-2 句：现在是否适合新增仓位、加仓或继续等待）

**组合适配：**（1-2 句：结合现有持仓和集中度，给出组合层面判断）

### 估值情景分析
（3-5 句：如果报告中使用了 TTM P/E、Forward P/E、利润率或市值，必须说明这些数字的来源、假设和敏感性。对强周期半导体尤其要说明当前利润是否处于周期高点/低点/正常化区间，以及在乐观/基准/悲观情景下，EPS、毛利率、收入增长或倍数如何变化。若材料不足以做出严谨情景分析，必须明确写出缺口，而不是把低 forward P/E 直接解释为便宜。）

### Broker-aware execution / 经纪商可执行约束
（2-4 句：明确说明 broker 名称、是否允许 fractional shares、最低订单金额、允许 / 禁止的 instruments，以及这些约束如何影响今日动作、买入方式和可执行仓位；如果允许 fractional shares，必须用 `max notional` 描述可执行仓位而不是只写整数股数；如果不允许 fractional shares，必须先核算一股是否同时满足 broker 最低订单金额与可执行预算；如果可执行仓位低于 broker 最低订单金额，必须落到 `DO_NOT_BUY`；如果连一股都买不起，必须明确写出原因并落到 `DO_NOT_BUY`。）

### Gate Evaluation
（2-4 句：把本次决策真正触发或生效的 policy gates 单独列出来，优先引用个人组合政策中的 `### Gate Evaluation`；如果没有额外触发，也要明确写“无额外 gate 触发”。不要把它们埋进别的段落里。）

"""


def _make_chair_tools(
    transcript: list[TranscriptTurn],
    fact_check_report: str,
    verified_claims: list[VerifiedClaim],
    quant_report: str = "",
    qual_report: str = "",
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
) -> list:
    decisive_claims_allowed = bool(
        evidence_bundle is not None
        and evidence_bundle.fundamental is not None
        and evidence_bundle.fundamental.decisive_claims_allowed
    )

    @function_tool
    def get_quant_report() -> str:
        """Return the quantitative research report (technical indicators, valuation, risk metrics)."""
        return quant_report or "（未生成定量研究报告）"

    @function_tool
    def get_qual_report() -> str:
        """Return the qualitative research report (management, moat, 10-K risks, news sentiment)."""
        return qual_report or "（未生成定性研究报告）"

    @function_tool
    def get_evidence_audit() -> str:
        """Return the evidence audit summary as JSON."""
        if evidence_bundle is None:
            return "（未生成证据审计）"
        audit = evidence_bundle.diagnostics.get("evidence_audit")
        if not isinstance(audit, dict):
            return "（未生成证据审计）"
        return json.dumps(audit, ensure_ascii=False, indent=2, default=str)

    @function_tool
    def get_evidence_bundle() -> str:
        """Return the structured EvidenceBundle as JSON."""
        if evidence_bundle is None:
            return "（未生成结构化证据包）"
        return evidence_bundle.to_decisive_prompt_json()

    @function_tool
    def get_evidence_item(namespace: str, key: str) -> str:
        """Return a single evidence item from the EvidenceBundle as JSON."""
        if evidence_bundle is None:
            return "（未生成结构化证据包）"
        item = evidence_bundle.get(namespace, key)
        if item is None:
            return f"Namespace '{namespace}' or key '{key}' not found."
        if namespace == "fundamental" and isinstance(item, FundamentalMetric) and item.validation_status in {"suspect", "invalid"}:
            return (
                f"Fundamental metric '{key}' is {item.validation_status} "
                "and withheld from decisive prompt-facing evidence."
            )
        return json.dumps(item.to_dict(), ensure_ascii=False, indent=2, default=str)

    @function_tool
    def get_transcript(indexed: bool = False) -> str:
        """Return the full debate transcript. Pass indexed=True to include turn numbers."""
        return format_transcript(transcript, indexed=indexed)

    @function_tool
    def get_turn(index: int) -> str:
        """Return a single turn from the transcript by its zero-based index."""
        if 0 <= index < len(transcript):
            t = transcript[index]
            return f"[{t['speaker']}]: {t['message']}"
        return f"Index {index} out of range. Transcript has {len(transcript)} turns (0–{len(transcript) - 1})."

    @function_tool
    def get_fact_check_report() -> str:
        """Return the full fact-checking report as a markdown string."""
        return fact_check_report or "（未运行事实核验）"

    @function_tool
    def get_risk_report() -> str:
        """Return the risk review report as a markdown string."""
        return risk_report or "（未运行风险审视）"

    @function_tool
    def get_personal_policy() -> str:
        """Return the personal portfolio policy and guardrails as markdown."""
        return personal_policy or "（未配置个人组合政策）"

    @function_tool
    def get_claims_by_status(status: str) -> str:
        """Return all verified claims filtered by status as JSON. Valid values: supported, partially supported, unsupported, contradicted, inference, forecast."""
        filtered = [c for c in verified_claims if c.get("status", "") == status]
        return json.dumps(filtered, ensure_ascii=False, indent=2)

    @function_tool
    def get_decisive_claims() -> str:
        """Return only the claims marked as severity=decisive as JSON."""
        if not decisive_claims_allowed:
            return "[]"
        decisive = [c for c in verified_claims if c.get("severity") == "decisive"]
        return json.dumps(decisive, ensure_ascii=False, indent=2)

    return [
        get_quant_report,
        get_qual_report,
        get_evidence_audit,
        get_evidence_bundle,
        get_evidence_item,
        get_transcript,
        get_turn,
        get_fact_check_report,
        get_risk_report,
        get_personal_policy,
        get_claims_by_status,
        get_decisive_claims,
    ]


def _normalize_personal_action_memo_body(body: str) -> str:
    """Collapse malformed top-level memo wrappers into the canonical body."""
    if not body:
        return body

    lines = body.splitlines()
    if not lines:
        return body

    first_line = lines[0].strip()
    if not re.match(r"^##\s+Personal Action Memo\s*$", first_line):
        return body

    marker = "\n\n### Personal Action Memo"
    next_section_index = body.find(marker)
    if next_section_index != -1:
        return body[next_section_index + len("\n\n") :].lstrip()

    return re.sub(r"^##\s+", "### ", body, count=1)


def _prepend_metadata_line(report: str, evidence_bundle: EvidenceBundle | None) -> str:
    if not evidence_bundle:
        return report

    asset = evidence_bundle.asset
    if not getattr(asset, "ticker", ""):
        return report

    market = resolve_market_metadata(
        asset.ticker,
        {
            "exchange": getattr(asset, "exchange", ""),
            "country": getattr(asset, "country", ""),
            "currency": getattr(asset, "currency", ""),
            "financialCurrency": getattr(asset, "currency", ""),
            "quoteType": "ETF" if str(getattr(asset, "asset_type", "")).lower() == "etf" else "EQUITY",
            "sector": getattr(asset, "sector", ""),
            "industry": getattr(asset, "industry", ""),
        },
    )
    metadata_line = market.metadata_line()
    body = _normalize_personal_action_memo_body(report.strip())
    if metadata_line and "**Metadata:**" not in body:
        fundamental_section = _fundamental_evidence_summary(evidence_bundle)
        if body.startswith("### Personal Action Memo"):
            next_section_index = body.find("\n\n### ", len("### Personal Action Memo"))
            if next_section_index != -1:
                action_card = body[:next_section_index].rstrip()
                remainder = body[next_section_index:].lstrip()
                sections = [section for section in (action_card, metadata_line, fundamental_section) if section]
                if remainder:
                    return "\n\n".join(sections) + "\n\n" + remainder
                return "\n\n".join(sections)

        sections = [section for section in (fundamental_section, body) if section]
        return f"{metadata_line}\n\n" + "\n\n".join(sections) if sections else metadata_line
    return report


def _fundamental_evidence_summary(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None or evidence_bundle.fundamental is None:
        return ""

    fundamental = evidence_bundle.fundamental
    lines = ["### Fundamental Evidence Summary", ""]
    lines.append(f"- Completeness: {fundamental.fundamental_completeness_score:.2f}")
    lines.append(f"- Decisive claims allowed: {'Yes' if fundamental.decisive_claims_allowed else 'No'}")
    lines.append(f"- Action strength cap: {fundamental.action_strength_cap.replace('_', ' ').title()}")
    if fundamental.missing_drivers:
        missing = ", ".join(fundamental.missing_drivers[:5])
        if len(fundamental.missing_drivers) > 5:
            missing += ", ..."
        lines.append(f"- Missing drivers: {missing}")
    else:
        lines.append("- Missing drivers: none")

    if fundamental.metrics:
        source_counts = Counter(metric.source_type for metric in fundamental.metrics.values())
        source_mix = ", ".join(f"{source}={count}" for source, count in sorted(source_counts.items()))
        lines.append(f"- Source mix: {source_mix}")
        source_quality = summarize_fundamental_source_quality(fundamental)
        if source_quality is not None:
            lines.append(f"- Primary source share: {float(source_quality.get('primary_share', 0.0)):.2f}")
        forward_eps = fundamental.metrics.get("forward_eps")
        if forward_eps is not None and forward_eps.source_count is not None:
            lines.append(f"- Forward EPS source count: {forward_eps.source_count}")

    return "\n".join(lines)


def _decision_context_summary(evidence_bundle: EvidenceBundle | None) -> tuple[str, str, str]:
    ticker = "（未提供标的）"
    position_status = "unknown"
    action_labels = ["WAIT", "WATCHLIST", "DO_NOT_BUY"]

    if evidence_bundle is None:
        return ticker, position_status, " / ".join(action_labels)

    asset_ticker = str(getattr(evidence_bundle.asset, "ticker", "")).strip().upper()
    if asset_ticker:
        ticker = asset_ticker

    decision_context = evidence_bundle.diagnostics.get("decision_context")
    if isinstance(decision_context, dict):
        context_ticker = str(decision_context.get("ticker", "")).strip().upper()
        if context_ticker:
            ticker = context_ticker
        context_status = str(decision_context.get("position_status", "")).strip().lower()
        if context_status:
            position_status = context_status
        context_labels = decision_context.get("allowed_action_labels")
        if isinstance(context_labels, list) and context_labels:
            action_labels = [str(label).strip() for label in context_labels if str(label).strip()]
    else:
        status_item = evidence_bundle.portfolio.get("position_status")
        if status_item is not None:
            position_status = str(status_item.value).strip().lower() or "unknown"
            if position_status == "existing_position":
                action_labels = ["HOLD", "HOLD_NO_ADD", "ADD", "TRIM", "EXIT_REVIEW"]
            elif position_status == "unknown":
                action_labels = ["WAIT", "WATCHLIST", "DO_NOT_BUY"]
            else:
                action_labels = ["BUY", "WAIT", "WATCHLIST", "DO_NOT_BUY"]

    return ticker, position_status, " / ".join(action_labels)


def _missing_fundamental_drivers_summary(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None or evidence_bundle.fundamental is None:
        return "无"

    missing = [driver for driver in evidence_bundle.fundamental.missing_fundamental_drivers if driver]
    if not missing:
        return "无"
    return " / ".join(missing)


def _decisive_claims_gate(evidence_bundle: EvidenceBundle | None) -> str:
    if evidence_bundle is None or evidence_bundle.fundamental is None:
        return "Unknown（未提供结构化证据包）"

    if evidence_bundle.fundamental.decisive_claims_allowed:
        return "Yes"

    suspect_or_invalid = [
        metric.name
        for metric in evidence_bundle.fundamental.metrics.values()
        if metric.validation_status in {"suspect", "invalid"}
    ]
    if suspect_or_invalid:
        preview = ", ".join(suspect_or_invalid[:3])
        if len(suspect_or_invalid) > 3:
            preview += ", ..."
        return (
            "No。存在 suspect / invalid 基础指标（"
            f"{preview}），这些数值不能支撑 decisive claim。若当前已有持仓，主席不得把结论写成 ADD / 加仓，"
            "必须改写为 HOLD_NO_ADD、减持、退出或 DO_NOT_BUY。"
        )

    return "No。若当前已有持仓，主席不得把结论写成 ADD / 加仓，必须改写为 HOLD_NO_ADD、减持、退出或 DO_NOT_BUY。"


def judge_debate(
    topic: str,
    transcript: list[TranscriptTurn],
    fact_check_report: str = "",
    verified_claims: list[VerifiedClaim] | None = None,
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
    runner: Any | None = None,
) -> str:
    """Score a bull/bear debate. Used standalone (no research reports required)."""
    tools = _make_chair_tools(
        transcript,
        fact_check_report,
        verified_claims or [],
        evidence_bundle=evidence_bundle,
        risk_report=risk_report,
        personal_policy=personal_policy,
    )
    ticker, position_status, position_action_labels = _decision_context_summary(evidence_bundle)
    sdk_agent = SdkAgent(
        name="Investment Committee Chair",
        instructions=_CHAIR_INSTRUCTIONS.format(
            topic=topic,
            bull_name=BULL_ANALYST_NAME,
            bear_name=BEAR_ANALYST_NAME,
            risk_name=RISK_ANALYST_NAME,
            personal_policy=personal_policy or PERSONAL_POLICY_CONTEXT,
            ticker=ticker,
            position_status=position_status,
            position_action_labels=position_action_labels,
            missing_fundamental_drivers=_missing_fundamental_drivers_summary(evidence_bundle),
        ),
        model=JUDGE_MODEL,
        tools=tools,
    )
    active_runner = runner or Runner
    result = active_runner.run_sync(
        sdk_agent,
        "Use get_evidence_audit(), get_evidence_bundle(), get_transcript(), get_fact_check_report(), get_risk_report(), get_personal_policy(), and get_decisive_claims() to score the debate.",
        max_turns=_TOOL_TURNS,
    )
    return _prepend_metadata_line(str(result.final_output or "").strip(), evidence_bundle)


def make_investment_decision(
    topic: str,
    transcript: list[TranscriptTurn],
    fact_check_report: str = "",
    verified_claims: list[VerifiedClaim] | None = None,
    quant_report: str = "",
    qual_report: str = "",
    position_context: str = "",
    evidence_bundle: EvidenceBundle | None = None,
    risk_report: str = "",
    personal_policy: str = "",
    runner: Any | None = None,
) -> str:
    """
    Produce a full Personal Action Memo by synthesising research reports,
    debate quality, fact-check results, and personal portfolio policy.

    Used by the investment workflow (workflow.py). Requires quant_report and
    qual_report to be populated for full signal coverage.
    """
    tools = _make_chair_tools(
        transcript, fact_check_report, verified_claims or [],
        quant_report=quant_report, qual_report=qual_report,
        evidence_bundle=evidence_bundle,
        risk_report=risk_report,
        personal_policy=personal_policy,
    )
    ticker, position_status, position_action_labels = _decision_context_summary(evidence_bundle)
    sdk_agent = SdkAgent(
        name="Investment Committee Chair",
        instructions=_DECISION_INSTRUCTIONS.format(
            topic=topic,
            bull_name=BULL_ANALYST_NAME,
            bear_name=BEAR_ANALYST_NAME,
            position_context=position_context or "（未配置持仓信息）",
            ticker=ticker,
            position_status=position_status,
            position_action_labels=position_action_labels,
            risk_name=RISK_ANALYST_NAME,
            personal_policy=personal_policy or PERSONAL_POLICY_CONTEXT or "（未配置个人组合政策）",
            decisive_claims_gate=_decisive_claims_gate(evidence_bundle),
            missing_fundamental_drivers=_missing_fundamental_drivers_summary(evidence_bundle),
        ),
        model=JUDGE_MODEL,
        tools=tools,
    )
    active_runner = runner or Runner
    result = active_runner.run_sync(
        sdk_agent,
        (
            "Read get_evidence_audit(), get_evidence_bundle(), get_quant_report(), get_qual_report(), get_transcript(), "
            "get_fact_check_report(), get_risk_report(), get_personal_policy(), and get_decisive_claims(), then produce the full "
            "Personal Action Memo following the required output format."
        ),
        max_turns=_TOOL_TURNS,
    )
    return _prepend_metadata_line(str(result.final_output or "").strip(), evidence_bundle)
