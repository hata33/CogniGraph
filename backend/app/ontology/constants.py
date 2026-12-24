"""本体模块的枚举常量。无依赖，供 models / rules / validator / 前端契约共用。"""

VERSION_DRAFT, VERSION_PUBLISHED, VERSION_ARCHIVED = "draft", "published", "archived"

CONCEPT_KINDS = ("entity", "event", "metric", "document", "role", "rule_concept")
RELATION_KINDS = ("compositional", "temporal", "causal_hypothesis", "ownership", "dependency", "generic")
ATTRIBUTE_DATATYPES = ("string", "number", "boolean", "date", "datetime", "enum", "money", "percent", "text")
CONSTRAINT_TYPES = ("required", "datatype", "range", "cardinality", "integrity")
RULE_OPERATORS = (">", ">=", "<", "<=", "==", "!=", "in", "not_in", "between", "contains", "exists", "missing")
REVIEW_PENDING, REVIEW_ACCEPTED, REVIEW_REJECTED = "pending", "accepted", "rejected"
INSTANCE_RELATION_KINDS = ("observed", "hypothesis", "derived")

# Capability 步骤 uses 前缀
CAPABILITY_USES_PREFIXES = ("builtin.", "tool.", "capability.", "llm.")
