# 07 · 开发流程

## 1. 分支模型

```
main        ──●──────────●──────────►   只放可发布、可演示的稳定版本
              \          /\
               \        /  \
develop         ●──●──●──●──●──●──►    日常集成分支，文档与阶段成果先到这里
                 \     /
feature/xxx        ●──●                 每个功能一个分支，从 develop 拉出
```

| 分支 | 用途 | 规则 |
| --- | --- | --- |
| `main` | 稳定版本 | 只接受来自 `develop` 的合并；每个阶段结束时合并一次并打 tag |
| `develop` | 集成分支 | 文档、阶段成果先提交到这里；始终可构建 |
| `feature/<模块>-<简述>` | 功能开发 | 从 `develop` 拉出，完成后合并回 `develop` 并删除 |
| `fix/<简述>` | 缺陷修复 | 从发现问题的分支拉出，修完合回 |
| `docs/<简述>` | 纯文档改动 | 可直接在 `develop` 上小步提交，较大改动走分支 |

当前阶段（文档期）：文档直接提交到 `develop`；开始写代码后再按 `feature/*` 开发。

## 2. 提交规范

使用 Conventional Commits：

```
<type>(<scope>): <subject>
```

| type | 说明 |
| --- | --- |
| `feat` | 新功能 |
| `fix` | 缺陷修复 |
| `docs` | 文档 |
| `refactor` | 重构 |
| `test` | 测试 |
| `chore` | 构建、依赖、工具 |
| `perf` | 性能 |

示例：

- `docs(architecture): 补充五层架构与技术选型`
- `feat(rag): 实现 BM25 + 向量混合检索`
- `feat(agent): 新增人工审批节点`

## 3. 阶段合并流程

1. 在 `develop` 上完成阶段全部功能，自测通过
2. 确认满足 [03-roadmap.md](03-roadmap.md) 中的「阶段完成标准」
3. 合并到 `main`，打 tag：`v0.<阶段号>.0`（如 `v0.2.0` 对应 Ontology Studio）
4. 更新 README 的状态清单

## 4. 规划中的目录结构

实际创建代码时再落地，届时同步更新本节。

```
CogniGraph/
├── backend/            # FastAPI + LangGraph
│   ├── app/
│   ├── mcp/            # MCP Server
│   └── tests/
├── frontend/           # React 19 + Vite
├── data/demo/          # 演示数据与生成脚本
├── docs/
│   └── modules/        # 各模块设计文档
├── deploy/             # Docker Compose、Nginx
└── .github/workflows/
```

## 5. 环境变量与密钥

- 密钥（LLM API Key 等）只放在本地 `.env`，`.env` 已加入 `.gitignore`
- 提交前确认没有把密钥写进文档或代码
- 提供 `.env.example` 列出所需变量
