# RYNIS

**RYNIS** is a modular, privacy-first personal AI assistant built for **Windows 11**, powered by a **Python** backend and a **PySide6** desktop interface.

> **Status:** Architecture & Project Skeleton (Milestone 0 complete — modules are not implemented yet.)

---

## Core Design Principles

1. **Modular Micro-Kernel Architecture** — Ten decoupled domain modules communicate through a typed Core Event Bus and service contracts instead of importing each other's internals.
2. **Thread & Async Safety** — The PySide6 UI thread renders strictly visual updates; AI calls, audio, vision, and automation run on background workers bridged via Qt signals.
3. **Zero-Trust Safety Gate** — Every side-effecting action (shell commands, file mutations, OS input, outbound requests) passes through **Safety and Permissions** before execution.
4. **Secret & Privacy Hygiene** — API keys are never committed to source control or logged. Production secret storage targets Windows Credential Manager. Screen Vision and Voice listeners are opt-in with visible state indicators and a kill switch.
5. **Windows 11 Native** — Designed around system tray integration, DPI awareness, global hotkeys, Windows notifications, and Windows UI Automation (`UIA`).

---

## Architecture Modules

| # | Module | Package | Responsibility |
| - | ------ | ------- | -------------- |
| 1 | **Desktop UI** | `src/rynis/modules/desktop_ui` | PySide6 window, chat workspace, tray icon, HUD indicators, approval prompts |
| 2 | **AI Brain** | `src/rynis/modules/ai_brain` | Provider-agnostic LLM orchestration, prompt management, tool calling, context assembly |
| 3 | **Voice Engine** | `src/rynis/modules/voice_engine` | Speech-to-text (STT), text-to-speech (TTS), audio I/O, voice activity detection |
| 4 | **Screen Vision** | `src/rynis/modules/screen_vision` | Opt-in screen capture, OCR, visual context extraction |
| 5 | **Computer Control** | `src/rynis/modules/computer_control` | Windows UI Automation, app launching, guarded mouse/keyboard & clipboard control |
| 6 | **Long-term Memory** | `src/rynis/modules/memory` | Local persistent notes, preferences, conversation history, semantic recall |
| 7 | **Wake Word** | `src/rynis/modules/wake_word` | Low-overhead always-on hotword detection triggering the Voice Engine |
| 8 | **Web Research** | `src/rynis/modules/web_research` | Search queries, page fetching, content extraction, source citation |
| 9 | **Task Automation** | `src/rynis/modules/task_automation` | Multi-step workflows, schedules, triggers, repeatable routines |
| 10 | **Safety and Permissions** | `src/rynis/modules/safety` | Risk classification, policy rules, human-in-the-loop approvals, kill switch, audit log |

Detailed diagrams, data flows, and module contracts live in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).  
Phased delivery plan lives in [ROADMAP.md](ROADMAP.md).

---

## Repository Layout

```text
Rynis/
├── .env.example                 # Secret variable template (copy to .env locally)
├── .gitignore                   # Blocks secrets, venv, caches, local runtime data
├── pyproject.toml               # Project metadata, pytest & ruff configuration
├── requirements.txt             # Minimal core dependencies (optional extras commented)
├── README.md
├── ROADMAP.md
├── config/
│   ├── settings.example.yaml    # Non-secret default settings template
│   └── permissions.example.yaml # Zero-trust permission policy template
├── docs/
│   └── ARCHITECTURE.md          # Detailed system architecture & contracts
├── assets/
│   ├── icons/
│   └── themes/
├── data/                        # Runtime storage (contents gitignored)
│   ├── memory/
│   └── logs/
├── scripts/
├── tests/
│   ├── unit/
│   └── integration/
└── src/
    └── rynis/
        ├── core/                # Event Bus, Config, Logging, Lifecycle, Contracts
        └── modules/             # The 10 isolated domain modules
```

---

## Local Setup (Planned for Milestone 1)

1. Install **Python 3.11+** (64-bit) on Windows 11.
2. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install core dependencies (kept minimal until later milestones):
   ```powershell
   pip install -r requirements.txt
   ```
4. Copy configuration templates without committing local overrides:
   ```powershell
   Copy-Item .env.example .env
   Copy-Item config\settings.example.yaml config\settings.yaml
   Copy-Item config\permissions.example.yaml config\permissions.yaml
   ```

---

## Security Policy

- **Never** hardcode API keys or commit `.env`, `config/settings.yaml`, `config/permissions.yaml`, or `data/` files.
- Use read-only defaults and explicit human approval for high-risk actions.
- Keep the emergency kill switch (`Ctrl+Shift+Escape`, configurable) wired before enabling any OS control module.
