# 模块设计 02 · 本体建模（Ontology Studio）

> 阶段 2（W3–W4）的设计。上位定位见 [../08-positioning.md](../08-positioning.md)，功能范围见 [../09-prd.md](../09-prd.md) §3.2，表规划见 [01-database.md](01-database.md)。
>
> 一句话：**本体不是给大模型补充的词汇表，而是让 AI 受企业知识、规则、数据约束的语义契约；Capability 把这份契约变成 Agent 可复用的执行能力。**

## 1. 设计目标

| 目标 | 含义 | 落点 |
| --- | --- | --- |
| 三类知识分开 | 事实（实例）、关系（传导假设）、规则（确定性判断）不能混在一起 | `OntologyInstance` / `Relation.kind` / `Rule` |
| AI 只产候选 | LLM 抽取结果进入 `draft`，经校验 + 人工审核才能 `published` | 版本状态机 + Evidence |
| 证据可追溯 | 每个概念、关系、规则、能力都关联原文片段 | `Evidence` 表 |
| 可计算 | 约束用 SHACL 思路校验实例；规则用确定性表达式执行 | `validator.py` / `rules.py` |
| 可执行 | 专家的工作方法沉淀为 Capability，Agent 可发现、可调用 | `Capability` + 步骤 DSL |
| 可治理 | 版本不可变、Diff、回滚 | `OntologyVersion` |

## 2. 元模型

```plaintext
Ontology ── OntologyVersion (draft → published → archived)
                ├── Concept ──── Attribute (datatype / range / unit / required)
                │      │         SemanticTerm (别名、同义词、口径)
                │      └── 继承 parent_id
                ├── Relation ──── domain / range / cardinality / kind
                ├── Constraint ── SHACL 风格：type / cardinality / range / integrity
                ├── Rule ──────── when(JSON 条件树) → then(动作) · scope · priority
                ├── Capability ── inputs · steps(DSL) · outputs · 依赖的 rule/concept
                ├── Evidence ──── document / chunk / page / 原文 / 抽取方式 / 置信度 / 审核状态
                └── Instance ──── concept_id · attributes(JSON) · validity(事实的时间范围)
                       └── InstanceRelation ── 事实关系 vs 传导假设 (kind)
```

### 2.1 与传统本体（RDFS/OWL）的对应与差异

| 本项目 | RDFS/OWL | 差异 |
| --- | --- | --- |
| Concept | `owl:Class` | 增加了 `kind`（entity / event / metric / document / role / rule_concept）用于给 Agent 提示"这是什么类型的东西" |
| Attribute | `owl:DatatypeProperty` / `owl:ObjectProperty` | 统一为一张表，用 `datatype` 区分；带 `unit`（元、%、万元）解决统计口径问题 |
| Relation | `owl:ObjectProperty` + cardinality | 增加 `kind`：`compositional`（整体-部分）、`temporal`（先后）、`causal_hypothesis`（业务传导假设）、`ownership`、`dependency`；**传导假设 ≠ 因果**，用 `confidence` 与 Evidence 标注 |
| SemanticTerm | `skos:altLabel` / `owl:sameAs` | 增加口径说明（`scope_note`），回答"营业收入"和"主营业务收入"能否比较 |
| Constraint | SHACL `sh:NodeShape` | 以 JSON 存储，自写轻量校验器；不引入 pySHACL（rdf 链路太重，个人项目不值） |
| Rule | SWRL / N3 | 自定义条件树，确定性执行，不走 LLM |
| Capability | — | **本项目新增**，OWL 没有"可执行能力"的概念 |
| Instance | `owl:NamedIndividual` | 增加事实有效时间范围 `valid_from / valid_to` |

## 3. 关键表字段（PostgreSQL / SQLite 共同可用的子集）

> 完整定义见 `backend/app/ontology/models.py` 与迁移 `xxxx_phase2_ontology.py`。

### 3.1 `ontology_versions`

| 字段 | 说明 |
| --- | --- |
| `status` | `draft` / `published` / `archived` |
| `version_label` | 如 `1.0.0`，published 后不可变 |
| `parent_version_id` | 从哪个版本派生，用于 Diff |
| `published_at / published_by` | 审核发布记录 |

所有子表都带 `version_id`；唯一约束都在 `version_id` 内（例如同一版本内 `concept.slug` 唯一），这样 draft 可以自由改，published 版本只读。

### 3.2 `rules`

```json
{
  "when": {"all": [
    {"attr": "debt_ratio", "op": ">", "value": 0.75},
    {"any": [{"attr": "revenue_yoy", "op": "<", "value": -0.2}]}
  ]},
  "then": {"level": "HIGH", "action": "CREATE_WARNING", "message": "资产负债率超过预警线"}
}
```

- 条件树节点：`{attr, op, value}` 或 `{all:[...]}` / `{any:[...]}` / `{not:{...}}`
- 算子：`> >= < <= == != in not_in between contains exists missing`
- `then` 是声明式的结果，不含代码；真正执行（创建预警、发通知）由 Agent 层决定
- `scope`（JSON）限定适用范围：`{"concept": "Enterprise", "industry": ["制造业"], "period": "quarterly"}`
- 规则绑定 `version_id`，规则版本跟随本体版本

### 3.3 `capabilities`

```json
{
  "inputs":  [{"name": "enterprise_id", "type": "string", "required": true},
              {"name": "period", "type": "string", "required": false, "default": "latest"}],
  "outputs": [{"name": "risk_level", "type": "enum", "of": ["LOW","MEDIUM","HIGH"]},
              {"name": "evidence", "type": "list<evidence>"}],
  "steps": [
    {"id": "load",   "uses": "tool.financial_data.query", "with": {"enterprise_id": "$input.enterprise_id", "period": "$input.period"}},
    {"id": "calc",   "uses": "capability.compute_indicators", "with": {"data": "$steps.load"}},
    {"id": "rules",  "uses": "builtin.rule_set", "with": {"rules": ["FINANCIAL_RISK_001","FINANCIAL_RISK_002"], "facts": "$steps.calc"}},
    {"id": "paths",  "uses": "builtin.risk_propagation", "with": {"start": "Enterprise", "relations": ["causal_hypothesis"]}},
    {"id": "report", "uses": "llm.summarize", "with": {"facts": "$steps.rules", "template": "risk_brief"}}
  ]
}
```

DSL 要点：

- `uses` 是能力引用，三种前缀：`builtin.*`（平台内置：规则集、传播路径、指标计算）、`tool.*`（MCP 工具）、`capability.*`（复用其他 Capability）、`llm.*`（LLM 节点，显式标出，便于审计哪些步骤是模型生成的）
- `with` 里的 `$input.x` / `$steps.x` 是引用语法，阶段 4 的执行器解析；阶段 2 只做**结构校验**（引用是否存在、步骤 id 不重复、无环）
- 阶段 2 不实现执行器，只提供 `validate_capability()`；执行在阶段 4（Agent Runtime）里作为 Skill 实现

### 3.4 `evidence`

每次 AI 抽取产生的候选对象都挂一条 Evidence。`review_status`：`pending → accepted / rejected`。人工审核界面上，审核员看到的是原文片段 + 候选结构，一键 accept/reject。

### 3.5 `ontology_instances` 与 `instance_relations`

- `attributes` 是 JSON，由 `validator` 按 Concept 的 Attribute 定义校验（类型、必填、范围、单位）
- `valid_from / valid_to` 表示事实的有效时间（"A 企业 2026Q3 资产负债率 78%"），不是数据库审计时间
- `InstanceRelation.kind` 区分：`observed`（在文档中观察到的事实关系，如"A 控股 B"）/ `hypothesis`（传导假设，来自规则或分析）/ `derived`（由计算得出）
- 实例层面的事实（如指标值）**不**放在图数据库里作为推理依据，而是作为规则引擎的输入；Neo4j 只是关系查询的投影（见 01-database.md §2）

## 4. 校验器（`validator.py`）

两层：

1. **结构校验**（编辑时即时调用）：Concept slug 唯一、Relation 的 domain/range 指向存在的 Concept、Attribute datatype 合法、Rule 条件树可解析、Capability 步骤引用无悬空
2. **约束校验**（针对实例，SHACL 思路）：

| Constraint.type | 语义 | 示例 |
| --- | --- | --- |
| `required` | 必填属性 | 企业必须有 `name` |
| `datatype` | 值类型 | `debt_ratio` 必须是 number |
| `range` | 数值范围 | `debt_ratio ∈ [0, 1]` |
| `cardinality` | 关系基数 min/max | 一个企业最多 1 个法定代表人 |
| `integrity` | 自定义 JSON 逻辑 | `net_profit <= revenue` |

输出 `ValidationResult(errors=[{path, code, message}])`，前端直接高亮。

## 5. 规则引擎（`rules.py`）

- 纯函数：`evaluate(condition_tree, facts) -> bool`，不触网，确定性
- 支持嵌套 `all / any / not`
- `apply_rules(rules, facts, scope_filter) -> list[RuleHit]`，`RuleHit` 含 `rule_id, rule_code, level, action, message, matched_conditions`
- 规则命中结果是**证据的一种**，后续在 Reasoning Engine 里与文档证据、数据事实一起组织
- 阶段 5 的"风险传导分析"在本模块上扩展：沿 `causal_hypothesis` 关系做路径查询，再对路径上每个节点应用规则

## 6. API（`/api/ontology/...`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/ontologies` | 本体列表 |
| POST | `/ontologies` | 创建本体（自动建 draft 版本） |
| GET | `/ontologies/{id}/versions` | 版本列表 |
| POST | `/ontologies/{id}/versions` | 从当前 published 派生新 draft |
| GET | `/versions/{vid}` | 版本详情（含全部概念/关系/规则/能力） |
| POST | `/versions/{vid}/publish` | 发布：先跑结构校验，失败拒绝 |
| GET | `/versions/{vid}/diff/{other_vid}` | 两版本 Diff |
| POST | `/versions/{vid}/concepts` ... | 各资源的 CRUD（概念、属性、术语、关系、约束、规则、能力、实例） |
| POST | `/versions/{vid}/validate` | 结构校验 |
| POST | `/versions/{vid}/instances/validate` | 用约束校验实例 |
| POST | `/rules/{rid}/evaluate` | 用给定 facts 评估单条规则 |
| POST | `/versions/{vid}/rules/apply` | 对 facts 应用整个规则集 |
| GET | `/evidence?status=pending` | 待审核证据 |
| POST | `/evidence/{id}/review` | accept / reject |

## 7. 阶段 2 范围与非目标

**做**：数据模型、CRUD、结构校验、实例约束校验、规则引擎、版本 Diff、Evidence 审核、AI 抽取（W4，`extractor.py`，产出 draft 候选 + Evidence）。

**不做**（后续阶段）：

- 图数据库写入（阶段 3 Outbox）
- Capability 执行器（阶段 4，作为 Skill）
- 风险传播路径查询（阶段 5，需要图）
- SHACL/pySHACL、RDF 序列化（面试讲清思路即可，不引入重量级依赖）
- 完整 RBAC（所有写操作记录 `created_by` 字段，但不做鉴权）

## 8. 面试讲点

1. 为什么事实、关系、规则要分三类？——因为它们的可信度和验证方式不同：事实看数据源，关系看文档证据，规则看版本与适用范围。混在一起就没法回答"这个结论依据是什么"。
2. 传导假设为什么不叫因果？——文档里说"订单下降导致收入下降"是业务经验，不是经过验证的因果关系；系统用 `kind=causal_hypothesis` + confidence 显式标注，下游结论相应降级。
3. 为什么自写校验器而不用 pySHACL？——需求只是类型/范围/基数/必填四类约束 + 实例校验；引入 RDF 序列化、reasoner 的收益小于成本。能讲清 SHACL 的 NodeShape/PropertyShape 思路就够了。
4. Capability 与工具（Tool）的区别？——Tool 是原子操作（查数据库），Capability 是带业务语义的流程（偿债风险分析），由多个 Tool/规则/LLM 步骤组成，可被多个 Agent 复用。这是"可执行知识"的落点。
5. 版本为什么不可变？——规则命中要能回答"当时按哪版规则判的"。published 版本只读，修改走新版本。
