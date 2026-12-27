"""Autonomous multi-step task planner for RYNIS (Gemini + safe offline fallback).

Converts natural-language typed instructions into validated, editable tool plans
restricted strictly to approved `PC_TOOL_DECLARATIONS`. Never emits arbitrary
shell/terminal commands and flags high-risk requests for explicit confirmation.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from rynis.modules.ai_brain.brain import AIBrain
from rynis.modules.ai_brain.providers.base import ConversationTurn
from rynis.modules.computer_control.tool_registry import PC_TOOL_DECLARATIONS
from rynis.modules.task_automation.contracts import (
    SAFE_RETRY_TOOLS,
    AutomationStep,
    AutomationTask,
)

_logger = logging.getLogger(__name__)

_ALLOWED_TOOLS = frozenset(d["name"] for d in PC_TOOL_DECLARATIONS)

_BLOCKED_SHELL_PATTERNS = (
    re.compile(r"\b(?:run|execute)\s+(?:powershell|cmd|bash|shell|terminal|script|command)\b", re.IGNORECASE),
    re.compile(r"\b(?:rm\s+-rf|del\s+/f|format\s+[a-z]:|regedit|bcdedit|netsh|schtasks)\b", re.IGNORECASE),
    re.compile(r"\b(?:bypass|disable)\s+(?:uac|windows\s+defender|firewall|security)\b", re.IGNORECASE),
)

_CONFIRM_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("delete", "This task involves deleting files/data — confirm before continuing."),
    ("remove file", "This task involves removing files — confirm before continuing."),
    ("overwrite", "This task may overwrite an existing file — confirm before continuing."),
    ("send email", "Sending emails requires explicit user confirmation."),
    ("send message", "Sending messages requires explicit user confirmation."),
    ("submit form", "Submitting forms requires explicit user confirmation."),
    ("purchase", "Making purchases requires explicit user confirmation."),
    ("buy ", "Making purchases requires explicit user confirmation."),
    ("checkout", "Completing checkout requires explicit user confirmation."),
)


def _extract_json_array(text: str) -> list[dict[str, Any]] | None:
    """Extract a JSON list of step dicts from a Gemini text response."""
    raw = text.strip()
    fence = re.search(r"```(?:json)?\s*(\[[\s\S]*?\])\s*```", raw, re.IGNORECASE)
    if fence:
        raw = fence.group(1)
    else:
        start = raw.find("[")
        end = raw.rfind("]")
        if start >= 0 and end > start:
            raw = raw[start : end + 1]
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
    except Exception:
        return None
    return None


def _default_retries(tool_name: str) -> int:
    return 1 if tool_name in SAFE_RETRY_TOOLS else 0


class AutonomousTaskPlanner:
    """Decomposes user instructions into safe, validated multi-step `AutomationTask` plans."""

    def __init__(
        self,
        ai_brain: AIBrain | None = None,
        memory_context_provider: Callable[[str], str] | None = None,
    ) -> None:
        self._brain = ai_brain
        self._memory_provider = memory_context_provider

    def create_plan(self, goal: str, *, use_ai: bool = True) -> AutomationTask:
        cleaned = goal.strip()
        if not cleaned:
            return AutomationTask(
                goal="",
                blocked_reason="Please enter a task instruction.",
                planner_source="validation",
            )

        # Zero-trust guard: block unrestricted shell/security-bypass instructions upfront
        for pat in _BLOCKED_SHELL_PATTERNS:
            if pat.search(cleaned):
                return AutomationTask(
                    goal=cleaned,
                    blocked_reason=(
                        "Blocked by Safety Gate: RYNIS never executes unrestricted AI-generated "
                        "terminal/shell commands or bypasses Windows security."
                    ),
                    planner_source="safety",
                )

        # Retrieve relevant approved project context from Long-Term Memory
        mem_context = ""
        if self._memory_provider is not None:
            try:
                mem_context = self._memory_provider(cleaned).strip()
            except Exception:
                mem_context = ""

        # Check deterministic rules first when fast offline planning is requested,
        # or try Gemini AI planner first when configured.
        steps: list[AutomationStep] = []
        source = "deterministic"

        if use_ai and self._brain is not None and self._brain.is_configured:
            ai_steps = self._plan_with_gemini(cleaned, mem_context)
            if ai_steps:
                steps = ai_steps
                source = "gemini"

        if not steps:
            steps = self._plan_deterministic(cleaned)
            source = "deterministic"

        if not steps:
            return AutomationTask(
                goal=cleaned,
                memory_context=mem_context,
                blocked_reason=(
                    "Could not map this instruction to approved PC Control tools yet. "
                    "Try specifying apps, folders, files, or websites (e.g. 'Open Notepad and type Hello')."
                ),
                planner_source=source,
            )

        # Annotate risky goals so UI highlights explicit confirmation upfront
        low = cleaned.lower()
        for kw, reason in _CONFIRM_KEYWORDS:
            if kw in low:
                for st in steps:
                    if kw in st.description.lower() or st.tool_name in ("create_text_file", "window_control"):
                        st.requires_confirmation = True
                        st.confirmation_prompt = reason

        return AutomationTask(
            goal=cleaned,
            steps=steps,
            planner_source=source,
            memory_context=mem_context,
        )

    def _plan_with_gemini(self, goal: str, memory_context: str) -> list[AutomationStep]:
        assert self._brain is not None
        tool_list = json.dumps(
            [{"name": d["name"], "description": d["description"], "parameters": d["parameters"]} for d in PC_TOOL_DECLARATIONS],
            indent=1,
        )
        system_prompt = (
            "You are RYNIS Autonomous Task Planner. Convert the user's goal into a minimal, safe JSON array "
            "of sequential desktop automation steps using ONLY the allowed tools below.\n"
            "Output ONLY a valid JSON array — no prose, no explanation.\n"
            "Each item MUST have: {\"tool_name\": \"...\", \"args\": {...}, \"description\": \"...\"}.\n"
            "Rules:\n"
            "- Never invent tools outside the list.\n"
            "- Never generate shell/terminal commands.\n"
            "- After opening a GUI app before typing into it, insert a {\"tool_name\": \"wait\", \"args\": {\"seconds\": 0.9}, \"description\": \"Wait for app window to focus\"}.\n"
            f"Allowed tools:\n{tool_list}"
        )
        if memory_context:
            system_prompt += f"\n\n{memory_context}"

        try:
            resp = self._brain._provider.generate(
                turns=[ConversationTurn(role="user", text=f"Plan steps for: {goal}")],
                system_instruction=system_prompt,
                model=self._brain._config.model,
                temperature=0.2,
                max_output_tokens=1024,
                enable_web_search=False,
                tool_declarations=None,
                tool_executor=None,
            )
            raw_items = _extract_json_array(resp.text)
            if not raw_items:
                return []
            validated: list[AutomationStep] = []
            for item in raw_items[:15]:
                tname = str(item.get("tool_name") or "").strip()
                if tname not in _ALLOWED_TOOLS:
                    _logger.warning("Planner ignored non-allowlisted tool: %s", tname)
                    continue
                args = item.get("args")
                if not isinstance(args, dict):
                    args = {}
                desc = str(item.get("description") or tname).strip()
                validated.append(
                    AutomationStep(
                        tool_name=tname,
                        args=args,
                        description=desc,
                        max_retries=_default_retries(tname),
                    )
                )
            return validated
        except Exception as exc:
            _logger.warning("Gemini planning failed, falling back to deterministic planner: %s", exc)
            return []

    def _plan_deterministic(self, goal: str) -> list[AutomationStep]:
        """Reliable offline planner for common multi-step Windows workflows."""
        steps: list[AutomationStep] = []
        # Support chained clauses like "open notepad and type Hi, then open calculator"
        clauses = [c.strip() for c in re.split(r"\b(?:and\s+then|then|;)\b", goal, flags=re.IGNORECASE) if c.strip()]
        for clause in clauses:
            steps.extend(self._plan_clause(clause))
        return steps

    @staticmethod
    def _plan_clause(text: str) -> list[AutomationStep]:
        low = text.lower().strip()
        out: list[AutomationStep] = []

        # 1. Open Notepad and type <sentence>
        m_note = re.match(
            r"^(?:open\s+)?notepad\s+(?:and\s+)?type\s+[\"']?(.+?)[\"']?$",
            text.strip(),
            re.IGNORECASE,
        )
        if m_note:
            sentence = m_note.group(1).strip()
            out.append(AutomationStep("open_application", {"name": "notepad"}, "Open Notepad", max_retries=1))
            out.append(AutomationStep("wait", {"seconds": 0.9}, "Wait for Notepad window", max_retries=1))
            out.append(AutomationStep("type_text", {"text": sentence}, f"Type '{sentence[:36]}'", max_retries=0))
            out.append(AutomationStep("get_active_window", {}, "Verify active window title", max_retries=1))
            return out

        # 2. Open Calculator and perform calculation
        m_calc = re.match(
            r"^(?:open\s+)?calc(?:ulator)?\s+(?:and\s+)?(?:calculate|compute|type|do)\s+([0-9+\-*/().\s=]+)$",
            text.strip(),
            re.IGNORECASE,
        )
        if m_calc:
            expr = m_calc.group(1).strip().rstrip("=").strip()
            out.append(AutomationStep("open_application", {"name": "calculator"}, "Open Calculator", max_retries=1))
            out.append(AutomationStep("wait", {"seconds": 0.9}, "Wait for Calculator window", max_retries=1))
            out.append(AutomationStep("type_text", {"text": expr}, f"Enter calculation '{expr}'", max_retries=0))
            out.append(AutomationStep("press_key", {"key": "enter"}, "Press Enter to evaluate", max_retries=0))
            return out

        # 3. Create folder <folder> [in <parent>] and text file <filename> [with <content>]
        m_ff = re.search(
            r"create\s+(?:a\s+)?(?:test\s+)?folder\s+[\"']?([a-zA-Z0-9_\- ]+?)[\"']?"
            r"(?:\s+in\s+(downloads|documents|desktop|pictures|data))?"
            r"(?:\s+and\s+(?:create\s+)?(?:a\s+)?(?:text\s+)?file\s+[\"']?([a-zA-Z0-9_\-.]+?)[\"']?"
            r"(?:\s+(?:with|containing)\s+[\"']?(.+?)[\"']?)?)?$",
            text.strip(),
            re.IGNORECASE,
        )
        if m_ff:
            folder_name = m_ff.group(1).strip()
            parent = (m_ff.group(2) or "documents").lower()
            filename = (m_ff.group(3) or "").strip()
            content = (m_ff.group(4) or f"Created by RYNIS autonomous task inside {folder_name}.").strip()
            out.append(
                AutomationStep(
                    "create_folder",
                    {"parent": parent, "name": folder_name},
                    f"Create folder '{folder_name}' in {parent}",
                    max_retries=0,
                )
            )
            if filename:
                out.append(
                    AutomationStep(
                        "create_text_file",
                        {"parent": parent, "folder": folder_name, "filename": filename, "content": content},
                        f"Create text file '{filename}' in {parent}/{folder_name}",
                        max_retries=0,
                    )
                )
            return out

        # 4. Open Chrome (or browser) and navigate to website
        m_web = re.match(
            r"^(?:open\s+(chrome|edge|firefox|browser)\s+(?:and\s+)?)?(?:go\s+to|navigate\s+to|open\s+website|open)\s+"
            r"(https?://\S+|[a-z0-9\-]+\.(?:com|org|net|io|dev|in|gov|edu|ai)(?:/\S*)?)$",
            text.strip(),
            re.IGNORECASE,
        )
        if m_web:
            browser = (m_web.group(1) or "").lower()
            url = m_web.group(2).strip()
            if browser in ("chrome", "edge", "firefox"):
                out.append(AutomationStep("open_application", {"name": browser}, f"Open {browser.title()}", max_retries=1))
                out.append(AutomationStep("wait", {"seconds": 1.0}, f"Wait for {browser.title()}", max_retries=1))
            out.append(AutomationStep("open_website", {"url": url}, f"Navigate to {url}", max_retries=0))
            return out

        # 5. Find / search file in Downloads / Documents / Desktop
        m_find = re.match(
            r"^(?:find|search\s+(?:for)?)\s+(?:a\s+)?(?:file(?:s)?\s+)?[\"']?([a-zA-Z0-9_\-. ]+?)[\"']?"
            r"(?:\s+in\s+(downloads|documents|desktop|pictures|data))?$",
            text.strip(),
            re.IGNORECASE,
        )
        if m_find:
            query = m_find.group(1).strip()
            folder = (m_find.group(2) or "").lower() or None
            out.append(
                AutomationStep(
                    "search_files",
                    {"query": query, "folder": folder},
                    f"Search for '{query}'" + (f" in {folder}" if folder else ""),
                    max_retries=1,
                )
            )
            return out

        # 6. Open folder
        m_dir = re.match(r"^open\s+(?:my\s+)?(downloads|documents|desktop|pictures|rynis|data)(?:\s+folder)?$", low)
        if m_dir:
            folder = m_dir.group(1)
            out.append(AutomationStep("open_folder", {"target": folder}, f"Open {folder.title()} folder", max_retries=1))
            return out

        # 7. Open application
        m_app = re.match(r"^open\s+([a-zA-Z0-9 ]{2,28})$", text.strip(), re.IGNORECASE)
        if m_app:
            app_name = m_app.group(1).strip()
            out.append(AutomationStep("open_application", {"name": app_name}, f"Open {app_name}", max_retries=1))
            return out

        # 8. Simple type text
        m_type = re.match(r"^type\s+[\"']?(.+?)[\"']?$", text.strip(), re.IGNORECASE)
        if m_type:
            val = m_type.group(1).strip()
            out.append(AutomationStep("type_text", {"text": val}, f"Type '{val[:36]}'", max_retries=0))
            return out

        return out
