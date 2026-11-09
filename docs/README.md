# 竞品雷达 · 项目文档

本目录为 **Web 控制台** 与 **Chrome 扩展** 的说明文档，涵盖要解决的问题、功能实现与技术架构。

| 文档 | 读者 | 内容 |
|------|------|------|
| [Web端-竞品雷达控制台.md](./Web端-竞品雷达控制台.md) | 后端 / 前端 / 产品 | FastAPI、mvp-demo P01–P06、Ollama Agent、价格与关键词 |
| [插件端-竞品雷达扩展.md](./插件端-竞品雷达扩展.md) | 扩展 / 全栈 | Side Panel、ATC 采集、Agent 同步、agent-bridge |

## 快速启动

```text
1. llmlocal/start.bat          → Agent @ http://127.0.0.1:5559
2. chrome://extensions       → 加载 extension/
3. 浏览器打开                 → http://127.0.0.1:5559/static/mvp-demo.html
```

## 仓库结构（顶层）

```text
竞品雷达/
├── docs/                 ← 本文档
├── extension/            ← Chrome 插件（MV3）
├── llmlocal/             ← 本地 Agent（FastAPI + SQLite + 静态 Demo）
│   ├── api/
│   ├── app/
│   ├── static/mvp-demo.html
│   └── start.bat
└── llmlocal/竞品商业情报AI-Agent平台_架构与路线图.md  ← 长线架构与 V1–V5 路线
```

## 数据流一句话

**插件采事实 → Agent 入库与算指标 → Web 展示与 LLM 分析 → 双向同步保持插件与库一致。**
