# z-eryuan · 陪伴型智能体（alita）

![z-eryuan](banner.svg)

[![GitHub release](https://img.shields.io/github/v/release/zcj-dev/alita)](https://github.com/zcj-dev/alita/releases)
[![CI](https://github.com/zcj-dev/alita/actions/workflows/ci.yml/badge.svg)](https://github.com/zcj-dev/alita/actions/workflows/ci.yml)
[![Secret Scan](https://github.com/zcj-dev/alita/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/zcj-dev/alita/actions/workflows/secret-scan.yml)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)
![deps](https://img.shields.io/badge/deps-requests%20%2B%20dotenv-lightgrey)

> **A companion agent runtime written from scratch in Python** — the ReAct / Plan-and-Execute /
> Reflexion loops, the three-tier memory and the tool registry are all hand-rolled. No LangChain,
> no agent framework, one HTTP dependency.

从一个「陪你看 AI 入门」的人设起步，做成一套**从零手写的 agent 运行时**：会话、画像、长期记忆、
任务规划与反思、工具调用、RAG 检索，全部自己写，方便看清每一步。

> 仓库名为 `alita`，项目名统一为 **z-eryuan**。代码里的内部标识符（`MONENGAgent`、
> `MONENG` 预设名）为历史命名，保持不动。

## 为什么要从这个项目看起

大多数「AI 智能体」教程是把 LangChain 拼起来。这个项目反过来——把框架会替你做的事拆开写一遍：

- **ReAct 循环**是它自己的 `for step in range(MAX_STEPS)`，不是黑盒 chain；
- **记忆**就是 `memory.json` 三个字段，能开文件看；
- **规划**是一次 prompt + 一次 `critique` 调用，失败了几轮你能数出来；
- 每一步都写日志（`alita.log`），调试时能回放模型到底想了什么。

## Highlights

- **Hand-written ReAct loop** — Thought → Action → Observation, stateless by design
  (reasoning decoupled from memory storage)
- **Three-tier memory** — short-term (session history) / long-term (`memory.json`, survives
  restarts) / working (ReAct scratchpad, never persisted)
- **Plan-and-Execute + Reflexion** — decompose → execute step by step → self-critique → retry
- **Modular prompt injection** — persona / memory / capability are independent sections, each
  rendered by its own module and assembled at runtime
- **9 tools** — calculator, time, weather, read file, web search, web fetch, save/recall memory,
  RAG search over local docs
- **OpenAI-compatible client** — one `requests` call; works with Groq / Qwen / DeepSeek / local
  gateways; supports streaming and logging

## Project status

| Piece | State | File |
|---|---|---|
| ReAct loop engine | ✅ | `alita/core/agent.py` |
| Session (short-term) | ✅ | `alita/core/session.py` |
| Tool registry | ✅ | `alita/core/tools.py` |
| Profile (persona) | ✅ | `alita/modules/profile.py` |
| Memory (long-term) | ✅ | `alita/modules/memory.py` |
| Planning + Reflexion | ✅ | `alita/modules/planning.py` |
| Built-in tools | ✅ | `alita/tools/builtin.py` |
| RAG over `docs/` | ✅ | `alita/tools/knowledge.py` |
| Unit tests + CI | ✅ | `tests/`, `.github/workflows/ci.yml` |

## Quick start

```bash
pip install -r requirements.txt
copy .env.example .env      # fill in LLM_API_KEY (and optionally LLM_BASE_URL / LLM_MODEL)
python main.py              # interactive chat
python demo.py              # 4 scripted scenes (memory → recall → tools → planning)
```

## Two modes

| Mode | Command | Engine | When |
|---|---|---|---|
| Chat | plain input | ReAct | casual talk, single-step tasks |
| Plan | `plan <task>` | Plan-and-Execute + Reflexion | multi-step tasks |

## Architecture

```
system prompt = persona + memory + capability (ReAct) + tool list
```

Each module renders its own section and injects it; none of them import each other.
`MONENGAgent` is the only place they are composed.

```
alita/
├── main.py                 # CLI entry: chat + plan modes
├── demo.py                 # 4 scripted scenes
├── tests/                  # unittest suite, no network needed
└── alita/
    ├── config.py           # single config entry point + logging
    ├── agent.py            # MONENGAgent: engine + session + profile + memory + planner
    ├── core/
    │   ├── llm.py          # OpenAI-compatible client (chat + stream)
    │   ├── tools.py        # Tool dataclass + registry
    │   ├── session.py      # short-term memory with trimming
    │   └── agent.py        # ReAct loop engine
    ├── modules/
    │   ├── profile.py      # persona definitions
    │   ├── memory.py       # long-term memory (JSON) + memory tools
    │   └── planning.py     # plan / critique
    └── tools/
        ├── builtin.py      # built-in tools
        └── knowledge.py    # RAG search over docs/
```

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

The suite is offline: LLM calls are stubbed, and it covers the ReAct tool-call parsing, session
trimming, memory search/add/delete, planner step parsing, the RAG keyword search and the
tool registry's error handling.

## Engineering notes

- **Tools fail softly.** `ToolRegistry.call` catches every exception and returns a string — a
  broken tool must never kill the agent loop.
- **Parsing is defensive.** `Action: name[arg]` is matched with a DOTALL regex and the loop keeps
  prompting the model if it emits neither an Action nor a Final Answer.
- **Secrets stay out.** `.env` is ignored; `.env.example` carries placeholders only.

## Roadmap

- memory retrieval → vector search (embedding + ChromaDB)
- knowledge search → semantic matching
- more tools (email, database, ...)

## License

MIT
