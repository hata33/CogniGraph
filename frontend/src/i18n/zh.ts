/**
 * 中文文案（默认语言，也是 key 缺失时的回退）。
 * 结构：按页面命名空间，扁平 key。
 */

export const zh = {
  // ---- 全局 / 布局 ----
  'app.title': 'CogniGraph',
  'menu.overview': '总览',
  'menu.knowledge': '知识资产中心',
  'menu.llm': 'LLM Gateway',
  'menu.supervisor': '多 Agent 编排',
  'menu.debugger': 'Agent Debugger',
  'menu.eval': 'Evaluation Lab',
  'menu.risk': '风险评审',
  'menu.ontology': 'Ontology Studio',
  'menu.rag': 'RAG Playground',
  'common.refresh': '刷新',
  'common.loading': '加载中…',
  'common.confirm': '确认',
  'common.cancel': '取消',
  'common.delete': '删除',
  'common.create': '创建',
  'common.submit': '提交',
  'common.search': '搜索',
  'common.none': '—',
  'common.selectPlaceholder': '请选择',
  'common.inputPlaceholder': '请输入',

  // ---- Dashboard ----
  'dashboard.title': '平台总览',
  'dashboard.health': '服务健康',
  'dashboard.health.ok': '正常运行',
  'dashboard.health.down': '服务不可用',
  'dashboard.health.unknown': '检测中',
  'dashboard.models': '可用模型',
  'dashboard.quickLinks': '快捷入口',

  // ---- 风险评审 ----
  'risk.title': '风险评审（PRD 首期：企业投后风险管理）',
  'risk.selectOntology': '选择本体',
  'risk.selectVersion': '选择已发布版本',
  'risk.level.HIGH': '高风险（立即处理）',
  'risk.level.MEDIUM': '关注（持续观察）',
  'risk.level.INFO': '正常',
  'risk.level.REVIEW_REQUIRED': '待补件（缺数据不判安全）',
  'risk.col.enterprise': '企业',
  'risk.col.level': '等级',
  'risk.col.period': '报告期',
  'risk.col.ruleHits': '命中条款',
  'risk.col.keyFacts': '关键数值',
  'risk.col.missing': '待补件',
  'risk.evidence': '证据',
  'risk.suggestion': '建议',
  'risk.suggestion.deadline': '期限 {n} 个工作日',
  'risk.guarantee.provides': '担保：为 {party} {relation}',
  'risk.guarantee.receives': '担保：受 {party} {relation}',
  'risk.exposure.title': '担保传导说明：{root}',
  'risk.exposure.direct': '直接担保人',
  'risk.exposure.indirect': '间接影响',
  'risk.exposure.empty': '未识别到传导路径',
  'risk.audit.title': '规则执行审计（跨季度判定记录）',
  'risk.audit.batchLabel': '批次标签（如 2026Q3）',
  'risk.audit.run': '生成审计批次',
  'risk.audit.pickOntology': '重选本体',
  'risk.audit.col.rule': '规则',
  'risk.audit.col.status': '判定',
  'risk.audit.col.batch': '批次',
  'risk.audit.col.missing': '缺失',
  'risk.audit.status.hit': '命中',
  'risk.audit.status.not_hit': '未命中',
  'risk.audit.status.missing_data': '缺数据',
  'risk.audit.status.error': '评估异常',
  'risk.audit.empty': '尚无审计记录——生成批次后可查看每家企业被每条规则的判定（含缺数据记录，不冒充安全）',
  'risk.reviewList': '刷新清单',
  'risk.dataPending': '数据待补',

  // ---- Supervisor ----
  'supervisor.title': '多 Agent 编排',
} as const

export type DictKey = keyof typeof zh
