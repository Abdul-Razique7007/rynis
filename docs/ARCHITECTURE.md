# RYNIS Software Architecture

## 1. High-Level Overview

RYNIS uses a **modular, event-driven micro-kernel architecture** tailored for Windows 11 desktop software.

- **`src/rynis/core/`** provides the lightweight runtime kernel: configuration, secret-safe logging, typed Event Bus, module lifecycle management, and shared interface contracts (`Protocol` / ABC).
- **`src/rynis/modules/`** contains **10 isolated feature modules**. Modules communicate strictly through the Core Event Bus and Orchestrator contracts — never via tangled cross-module imports.

```mermaid
flowchart TB
    User["User (Windows 11)"]

    subgraph UI["Presentation Layer"]
        DesktopUI["1. Desktop UI (PySide6)"]
        Tray["Tray / Global Hotkey / HUD"]
    end

    subgraph Kernel["Core Micro-Kernel (src/rynis/core)"]
        Bus["Typed Event Bus + Qt Signal Bridge"]
        Orch["Orchestrator & Module Registry"]
        Cfg["Config, Logging (Redacted) & Contracts"]
    end

    subgraph Intelligence["Reasoning & Context"]
        Brain["2. AI Brain"]
        Memory["6. Long-term Memory"]
        Research["8. Web Research"]
    end

    subgraph Perception["Perception"]
        Wake["7. Wake Word"]
        Voice["3. Voice Engine"]
        Vision["4. Screen Vision"]
    end

    subgraph Execution["Guarded Execution"]
        Safety["10. Safety and Permissions Gate"]
        Auto["9. Task Automation"]
        Control["5. Computer Control (Win32 / UIA)"]
    end

    User <--> DesktopUI
    User <--> Tray
    User --> Wake
    User <--> Voice

    DesktopUI <--> Bus
    Tray <--> Bus
    Wake --> Voice
    Voice <--> Bus
    Vision --> Bus
    Brain <--> Bus
    Memory <--> Bus
    Research <--> Bus
    Auto <--> Bus
    Orch <--> Bus

    Bus --> Safety
    Safety -- "Approved + Audited" --> Control
    Safety -- "Approval Request" --> DesktopUI
    Control --> Bus
```

---

## 2. Concurrency & Threading Model

PySide6 requires all GUI widget mutations to occur on the **Qt main thread**. Blocking calls (network requests, LLM inference, audio streams, OCR, UI Automation) must never run on the UI thread.

| Execution Context | Responsibilities |
| ----------------- | ---------------- |
| **Qt Main Thread** | PySide6 widgets, system tray, animations, approval dialogs |
| **Async / Worker Pool** | AI Brain streaming, Web Research HTTP calls, Memory queries, Task Automation |
| **Dedicated Audio Threads** | Wake Word ring buffer & Voice Engine capture/playback (low latency) |
| **Guarded Action Worker** | Serialized execution of approved `computer_control` commands with kill-switch checks |

The Core **Event Bus** decouples producers from consumers and exposes a Qt signal adapter so events emitted from background threads safely marshal onto the main thread.

---

## 3. Core Action Flow (With Safety Gate)

Every action with external or OS side effects follows a zero-trust path:

```mermaid
sequenceDiagram
    participant U as User
    participant V as Voice / Desktop UI
    participant B as AI Brain
    participant S as Safety & Permissions
    participant C as Computer Control
    participant L as Audit Log

    U->>V: Request (text or voice)
    V->>B: UserPromptEvent
    B->>B: Assemble context (Memory / Vision / Research)
    B->>S: ActionRequestEvent (tool, args, risk_tier)
    alt Low Risk (allowed)
        S->>C: Execute approved action
    else Medium / High Risk (ask)
        S->>V: ApprovalRequestEvent (human-readable preview)
        V->>U: Show Allow / Deny prompt
        U->>V: Approve or Deny
        V->>S: ApprovalDecisionEvent
        opt Approved
            S->>C: Execute approved action
        end
    else Critical Risk (denied)
        S-->>B: ActionDeniedEvent
    end
    S->>L: Record immutable audit entry
    C-->>V: ActionResultEvent
```

---

## 4. Module Boundaries & Responsibilities

| Module | Directory | Owns | Does NOT Own |
| ------ | --------- | ---- | ------------ |
| **1. Desktop UI** | `modules/desktop_ui` | Windows, widgets, themes, tray, user prompts, visual status | Business logic, direct LLM/API calls, OS automation |
| **2. AI Brain** | `modules/ai_brain` | LLM adapters, streaming, prompts, tool schema & planning | Direct file/mouse/shell execution, UI rendering |
| **3. Voice Engine** | `modules/voice_engine` | Mic/speaker streams, VAD, STT & TTS adapters | Always-on hotword detection, conversation policy |
| **4. Screen Vision** | `modules/screen_vision` | Opt-in screen/window capture, OCR, frame metadata | Mouse/keyboard input, permanent screenshot storage |
| **5. Computer Control** | `modules/computer_control` | Win32/UIA inspection, app launch, clipboard, guarded input | Deciding *whether* an action is allowed |
| **6. Long-term Memory** | `modules/memory` | Local persistence, retrieval, retention/deletion controls | Sending data off-device without user action |
| **7. Wake Word** | `modules/wake_word` | Low-power local audio detection emitting wake events | Full speech transcription or LLM calls |
| **8. Web Research** | `modules/web_research` | Search queries, polite fetching, extraction, citations | Unbounded crawling or executing downloaded code |
| **9. Task Automation** | `modules/task_automation` | Workflow definitions, scheduler, retries, run history | Bypassing Safety Gate for individual steps |
| **10. Safety & Permissions** | `modules/safety` | Policy evaluation, risk scoring, HITL approvals, kill switch, audit logs | Executing user tasks directly |

---

## 5. Configuration, Secrets & Data Isolation

- **Secrets:** Stored in `.env` during early local development (gitignored) and migrated to **Windows Credential Manager** (`keyring`) in Milestone 2. Never logged, committed, or returned in UI error messages.
- **Non-secret config:** `config/settings.yaml` and `config/permissions.yaml` (copied from `*.example.yaml` templates).
- **Runtime data:** Stored under `./data/` in portable development mode (gitignored) and `%LOCALAPPDATA%\RYNIS` for packaged installs.
- **Prompt-injection defense:** Untrusted text from Web Research or Screen Vision OCR is tagged as data, never elevated to system instructions or permission overrides.

---

## 6. Architectural Decisions Deferred Until Needed

To avoid premature complexity and unnecessary packages:
- **LLM SDK(s):** Selected in Milestone 2 behind `LLMProvider`.
- **Vector store:** Deferred until Milestone 3 (evaluate SQLite FTS5 vs. `sqlite-vec` vs. `chromadb`).
- **STT/TTS & Wake Word engines:** Selected in Milestone 4 based on offline/cloud latency & Windows hardware budget.
- **Packaging tool:** Evaluated in Milestone 7 (PyInstaller vs. Nuitka).
