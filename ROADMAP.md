# RYNIS Development Roadmap

Development proceeds in small, verifiable vertical slices. Each milestone adds only the dependencies it needs and leaves the app runnable and tested.

---

## Milestone 0 — Architecture & Repository Skeleton *(Current)*
- [x] Inspect empty workspace.
- [x] Create modular folder structure for `core/` and all 10 domain modules.
- [x] Add `README.md`, `ROADMAP.md`, `docs/ARCHITECTURE.md`, `requirements.txt`, `pyproject.toml`.
- [x] Add `.gitignore`, `.env.example`, and example config/permission templates (no secrets).
- [ ] Review and confirm architecture + Milestone 1 scope.

---

## Milestone 1 — Core Foundation & Desktop Shell *(Next)*
**Goal:** A clean, responsive Windows 11 PySide6 desktop shell wired to the Core micro-kernel using mock/echo responses — zero paid APIs, microphone, or OS automation yet.

- [ ] Install Python 3.11+ and set up `.venv` with minimal `requirements.txt`.
- [ ] Implement `src/rynis/core/`:
  - Typed configuration loader (`.env` + `config/settings.yaml`, validated via Pydantic).
  - Rotating structured logger with automatic secret redaction.
  - Lightweight Event Bus (pub/sub) + Qt signal bridge for UI thread safety.
  - `BaseModule` lifecycle interface (`start`, `stop`, `health`) and module registry.
- [ ] Implement initial `desktop_ui` (PySide6):
  - Windows 11 dark-themed main window with chat transcript, input box, and status bar.
  - Module status indicator panel showing enabled/disabled state for all 10 modules.
  - System tray icon (show/hide/quit) and emergency kill-switch button stub.
  - Background worker thread emitting simulated responses over the Event Bus.
- [ ] Add unit tests for config loading, secret redaction, and Event Bus dispatch.

**Exit Criteria:** Launches cleanly on Windows 11, stays responsive under background events, logs without leaking secrets, and passes unit tests.

---

## Milestone 2 — AI Brain & Safety Gate Baseline
**Goal:** Real conversational intelligence behind a provider-agnostic interface, plus the Safety policy foundation before any tools are enabled.

- [ ] Define `LLMProvider` contract and implement one primary adapter (cloud API or local Ollama).
- [ ] Stream tokens asynchronously to `desktop_ui` via the Event Bus.
- [ ] Add prompt/system-instruction manager and bounded conversation window.
- [ ] Integrate OS `keyring` (Windows Credential Manager) for API key storage.
- [ ] Implement `safety` core: risk tier classifier, policy loader (`permissions.yaml`), audit logger, and UI approval modal stub.

**Exit Criteria:** Multi-turn streaming chat works with secrets stored securely and zero side-effect tools allowed without passing the Safety Gate.

---

## Milestone 3 — Long-Term Memory
**Goal:** Persistent, user-inspectable local memory.

- [ ] Local SQLite store for conversations, pinned facts, and user preferences under `data/memory/` (or `%LOCALAPPDATA%\RYNIS`).
- [ ] Add lightweight semantic/embedding recall only after evaluating storage/RAM footprint.
- [ ] Memory viewer/editor & delete controls inside `desktop_ui`.

**Exit Criteria:** RYNIS recalls user-approved facts across restarts and lets users inspect, edit, or wipe stored memory.

---

## Milestone 4 — Voice Engine & Wake Word
**Goal:** Natural, low-latency hands-free voice interaction.

- [ ] `voice_engine`: push-to-talk first, microphone capture, VAD, STT adapter, and TTS playback with barge-in/interrupt.
- [ ] Clear active-mic visual badge in Desktop UI & system tray.
- [ ] `wake_word`: low-CPU local hotword listener triggering `voice_engine` only on match.

**Exit Criteria:** Reliable push-to-talk and optional wake-word conversation with instant mute and kill-switch support.

---

## Milestone 5 — Screen Vision & Computer Control (Guarded)
**Goal:** Contextual screen awareness and safe Windows 11 automation.

- [ ] `screen_vision`: explicit opt-in region/window capture, OCR/vision model routing, automatic temp-image cleanup.
- [ ] `computer_control`: app launching, clipboard, window management, and Windows UI Automation (`UIA`) first; coordinate mouse/keyboard fallback last.
- [ ] Enforce mandatory Safety Gate previews and human-in-the-loop confirmation for medium/high-risk actions.
- [ ] Wire global emergency kill switch (`Ctrl+Shift+Escape`) to immediately halt active actions.

**Exit Criteria:** RYNIS can inspect an active window on request and execute approved Windows tasks safely, with complete audit logs and instant abort.

---

## Milestone 6 — Web Research & Task Automation
**Goal:** Up-to-date research with citations and repeatable personal workflows.

- [ ] `web_research`: pluggable search provider, safe HTTP fetching, text extraction, domain filtering, and inline source citations.
- [ ] `task_automation`: declarative workflow engine, scheduled triggers, retry/timeout handling, and Safety Gate enforcement per step.
- [ ] Desktop UI dashboard for reviewing scheduled tasks and run history.

**Exit Criteria:** Multi-step cited research reports and scheduled local routines run reliably under permission policies.

---

## Milestone 7 — Polish, Packaging & Performance
- [ ] Windows 11 installer / packaged executable evaluation (PyInstaller / Nuitka).
- [ ] Startup launch option, auto-update strategy, crash reporting (local only by default).
- [ ] End-to-end integration tests, latency profiling, memory usage tuning.
- [ ] Security audit of permissions, secret storage, and prompt-injection defenses.
