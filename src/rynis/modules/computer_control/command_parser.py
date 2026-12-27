"""Natural-language command parser converting user text into validated ControlPlans.

Handles single & compound instructions (English + Hinglish), detects ambiguity,
and flags high-risk / confirmation-required commands cleanly.
Never generates arbitrary shell commands.
"""

from __future__ import annotations

import re

from rynis.modules.computer_control.contracts import (
    ActionType,
    ControlAction,
    ControlPlan,
)
from rynis.modules.safety.gate import RiskLevel

_PREFIX_RE = re.compile(r"^\s*(?:hey\s+)?rynis[,:\s]+", re.IGNORECASE)
_DENY_PATTERNS = (
    r"\bformat\s+(?:drive|disk|[a-z]:)",
    r"\bregedit\b|\bregistry\b",
    r"\bdisable\s+(?:uac|firewall|defender|antivirus)",
    r"\bbypass\s+(?:uac|security|permission)",
    r"\bshutdown\b|\brestart\s+pc\b",
    r"\brm\s+-rf\b|\bdel\s+/[fsq]",
    r"\bpowershell\s+-e|\bcmd\s+/c",
)
_CONFIRM_PATTERNS = (
    (r"\b(?:submit|post)\s+(?:form|order|payment)", "Submitting a form requires confirmation."),
    (r"\b(?:buy|purchase|checkout|pay)\b", "Making a purchase requires explicit confirmation."),
    (r"\bsend\s+(?:message|email|mail|whatsapp|sms)", "Sending a message requires explicit confirmation."),
)

_FOLDER_ALIASES = (
    "downloads",
    "download",
    "documents",
    "document",
    "docs",
    "desktop",
    "pictures",
    "photos",
    "videos",
    "music",
)


def parse_control_command(raw_text: str) -> ControlPlan | None:
    """Parse a natural-language PC control command.

    Returns `None` when the text is clearly a normal chat/AI question so it
    flows straight to the Gemini AI Brain untouched.
    """
    cleaned = _PREFIX_RE.sub("", raw_text.strip()).strip()
    if not cleaned:
        return None
    low = cleaned.lower().rstrip(".!?")
    clean_np = cleaned.rstrip(".!?").strip()

    # Block dangerous shell/security bypass instructions immediately
    for pat in _DENY_PATTERNS:
        if re.search(pat, low):
            return ControlPlan(
                raw_command=raw_text,
                blocked_reason="Blocked by Safety Policy: dangerous system/security command is not allowed.",
            )

    # WhatsApp Hinglish/English message: "WhatsApp par [contact] ko [message] bhejo"
    m_wa_hi = re.match(
        r"^(?:whatsapp|व्हाट्सएप|वट्सऐप)\s+(?:par|pe|per)\s+(.+?)\s+ko\s+[\"']?(.+?)[\"']?\s+(?:bhejo|bhej\s+do|send\s+karo)$",
        clean_np,
        re.IGNORECASE,
    )
    m_wa_en = re.match(
        r"^(?:send\s+(?:a\s+)?whatsapp(?:\s+message)?\s+to|message\s+on\s+whatsapp\s+to)\s+(.+?)\s+(?:saying|message|text|:)\s+[\"']?(.+?)[\"']?$",
        clean_np,
        re.IGNORECASE,
    )
    m_wa = m_wa_hi or m_wa_en
    if m_wa:
        contact = m_wa.group(1).strip()
        msg_body = m_wa.group(2).strip()
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.WHATSAPP_SEND,
                    {"contact": contact, "message": msg_body},
                    f"Send WhatsApp message to '{contact}'",
                    RiskLevel.HIGH,
                    requires_confirmation=True,
                    confirmation_prompt=(
                        "Confirm WhatsApp Message:\n\n"
                        f"Recipient: {contact}\n"
                        f"Message: {msg_body}\n\n"
                        "Send this message now?"
                    ),
                )
            ],
        )

    # Guard risky external actions (form submit, purchases, generic messages)
    for pat, reason in _CONFIRM_PATTERNS:
        if re.search(pat, low):
            return ControlPlan(
                raw_command=raw_text,
                ambiguous=True,
                clarification=f"{reason} Please confirm manually inside the app — RYNIS will not do this automatically.",
            )

    # Hinglish "Notepad mein likho hello" / "Notepad me type hello"
    m_hi_type = re.match(
        r"^([a-z0-9 ._]+?)\s+(?:mein|me|main)\s+(?:likho|type\s+karo|write\s+karo)\s+[\"']?(.+?)[\"']?$",
        clean_np,
        re.IGNORECASE,
    )
    if m_hi_type:
        app = m_hi_type.group(1).strip()
        txt = m_hi_type.group(2).strip()
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(ActionType.APP_OPEN, {"name": app}, f"Open {app}", RiskLevel.MEDIUM),
                ControlAction(ActionType.WAIT, {"seconds": 0.9}, f"Wait for {app} focus", RiskLevel.LOW),
                ControlAction(ActionType.KEY_TYPE, {"text": txt}, f"Type '{txt[:40]}'", RiskLevel.MEDIUM),
            ],
        )

    # Hinglish/English "Calculator kholo aur 250 + 350 calculate karo"
    m_hi_calc = re.match(
        r"^(?:calc(?:ulator)?|कैलकुलेटर)\s+(?:kholo|open\s+karo|open)\s+(?:aur|and)\s+([0-9+\-*/().\s]+?)\s+(?:calculate\s+karo|calculate|compute|solve)$",
        clean_np,
        re.IGNORECASE,
    )
    if m_hi_calc:
        expr = m_hi_calc.group(1).strip()
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(ActionType.APP_OPEN, {"name": "calculator"}, "Open Calculator", RiskLevel.MEDIUM),
                ControlAction(ActionType.WAIT, {"seconds": 0.9}, "Wait for Calculator focus", RiskLevel.LOW),
                ControlAction(ActionType.KEY_TYPE, {"text": expr}, f"Type calculation '{expr}'", RiskLevel.MEDIUM),
                ControlAction(ActionType.KEY_PRESS, {"key": "enter"}, "Press Enter to evaluate", RiskLevel.LOW),
            ],
        )

    # Save text file on Desktop/Documents/Downloads (flexible phrasing!)
    m_save = re.match(
        r"^save\s+(?:a\s+)?(?:text\s+)?file\s+(?:named\s+)?[\"']?([a-zA-Z0-9_\-.]+?)[\"']?\s+(?:on|in|to)\s+(desktop|documents|downloads)(?:\s+(?:with|containing)\s+[\"']?(.+?)[\"']?)?$",
        clean_np,
        re.IGNORECASE,
    )
    if m_save:
        fname = m_save.group(1).strip()
        folder = m_save.group(2).lower()
        content = (m_save.group(3) or "Created by RYNIS.").strip()
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.FILE_CREATE_FILE,
                    {"parent": folder, "folder": "", "filename": fname, "content": content},
                    f"Save '{fname}' on {folder.title()}",
                    RiskLevel.MEDIUM,
                )
            ],
        )

    # Compound "open X and type Y"
    m_compound = re.match(
        r"^(?:open|launch|start)\s+([a-z0-9 ._]+?)\s+and\s+(?:type|write)\s+(.+)$",
        cleaned,
        re.IGNORECASE,
    )
    if m_compound:
        app = m_compound.group(1).strip()
        text_to_type = m_compound.group(2).strip().strip('"').strip("'")
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.APP_OPEN,
                    {"name": app},
                    f"Open {app}",
                    RiskLevel.MEDIUM,
                ),
                ControlAction(
                    ActionType.WAIT,
                    {"seconds": 0.9},
                    f"Wait for {app} focus",
                    RiskLevel.LOW,
                ),
                ControlAction(
                    ActionType.KEY_TYPE,
                    {"text": text_to_type},
                    f"Type '{text_to_type[:40]}'",
                    RiskLevel.MEDIUM,
                ),
            ],
        )

    # Ambiguous bare verbs
    if low in ("open", "open file", "open it", "delete", "delete it", "move", "move file", "rename", "type"):
        return ControlPlan(
            raw_command=raw_text,
            ambiguous=True,
            clarification=f"'{cleaned}' is ambiguous — please specify which app, file, folder, or text you mean.",
        )

    # Screenshot
    if any(p in low for p in ("take a screenshot", "take screenshot", "capture screen", "screenshot lo")):
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(ActionType.SCREENSHOT, {}, "Capture primary screen", RiskLevel.LOW)
            ],
        )

    # Scrolling (English + Hinglish)
    if re.search(r"\b(?:scroll\s+down|neeche\s+scroll|niche\s+scroll)\b", low):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.MOUSE_SCROLL, {"direction": "down", "clicks": 6}, "Scroll down", RiskLevel.LOW)],
        )
    if re.search(r"\b(?:scroll\s+up|upar\s+scroll)\b", low):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.MOUSE_SCROLL, {"direction": "up", "clicks": 6}, "Scroll up", RiskLevel.LOW)],
        )

    # Folder opening ("open my Downloads folder", "downloads folder kholo")
    m_folder = re.match(r"^(?:open|show)\s+(?:my\s+)?(" + "|".join(_FOLDER_ALIASES) + r")(?:\s+folder)?$", low)
    if not m_folder:
        m_folder = re.match(r"^(" + "|".join(_FOLDER_ALIASES) + r")(?:\s+folder)?\s+kholo$", low)
    if m_folder:
        folder = m_folder.group(1)
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.FILE_OPEN_FOLDER,
                    {"target": folder},
                    f"Open {folder.title()} folder",
                    RiskLevel.MEDIUM,
                )
            ],
        )

    # Search files ("search for PDF files", "find invoice.pdf")
    m_search = re.match(r"^(?:search|find)\s+(?:for\s+)?([a-z0-9._\-]+)(?:\s+files?)?$", low)
    if m_search:
        term = m_search.group(1).strip()
        if term not in ("on", "web", "google", "online"):
            return ControlPlan(
                raw_command=raw_text,
                actions=[
                    ControlAction(
                        ActionType.FILE_SEARCH,
                        {"query": term},
                        f"Search files matching '{term}'",
                        RiskLevel.LOW,
                    )
                ],
            )

    # Create folder ("create folder Projects in Documents", "create a folder named RYNIS_TEST on Desktop")
    m_mkdir = re.match(
        r"^create\s+(?:a\s+)?folder\s+(?:named\s+)?([a-zA-Z0-9 _\-]+?)(?:\s+(?:in|on)\s+(" + "|".join(_FOLDER_ALIASES) + r"))?$",
        clean_np,
        re.IGNORECASE,
    )
    if m_mkdir:
        name = m_mkdir.group(1).strip()
        parent = (m_mkdir.group(2) or "documents").lower()
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.FILE_CREATE_FOLDER,
                    {"parent": parent, "name": name},
                    f"Create folder '{name}' in {parent.title()}",
                    RiskLevel.MEDIUM,
                )
            ],
        )

    # Delete file (ALWAYS requires explicit confirmation!)
    m_del = re.match(r"^delete\s+(?:file\s+)?(.+)$", cleaned, re.IGNORECASE)
    if m_del:
        target = m_del.group(1).strip().strip('"')
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.FILE_DELETE,
                    {"target": target},
                    f"Delete '{target}'",
                    RiskLevel.HIGH,
                    requires_confirmation=True,
                    confirmation_prompt=f"Permanently delete '{target}'? This cannot be undone.",
                )
            ],
        )

    # Window switching / minimize / maximize / close
    if any(p in low for p in ("previous window", "last window", "alt tab", "switch window", "pichli window")):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.WINDOW_SWITCH, {"query": "previous"}, "Switch to previous window", RiskLevel.LOW)],
        )
    m_sw = re.match(r"^switch\s+to\s+(.+)$", low)
    if m_sw:
        target = m_sw.group(1).strip()
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.WINDOW_SWITCH, {"query": target}, f"Switch to '{target}'", RiskLevel.LOW)],
        )
    if any(p in low for p in ("minimize window", "minimize active", "window minimize")):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.WINDOW_MINIMIZE, {}, "Minimize active window", RiskLevel.LOW)],
        )
    if any(p in low for p in ("maximize window", "maximize active", "window maximize")):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.WINDOW_MAXIMIZE, {}, "Maximize active window", RiskLevel.LOW)],
        )
    if any(p in low for p in ("close window", "close active window", "close this window")):
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.WINDOW_CLOSE,
                    {},
                    "Close active window",
                    RiskLevel.HIGH,
                    requires_confirmation=True,
                    confirmation_prompt="Close the currently active window?",
                )
            ],
        )

    # Browser tabs & websites
    if low in ("new tab", "open new tab"):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.BROWSER_TAB_NEW, {}, "Open new browser tab", RiskLevel.LOW)],
        )
    if low in ("next tab", "switch tab"):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.BROWSER_TAB_NEXT, {}, "Switch to next tab", RiskLevel.LOW)],
        )
    if low in ("previous tab", "prev tab"):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.BROWSER_TAB_PREV, {}, "Switch to previous tab", RiskLevel.LOW)],
        )
    if low in ("close tab", "close browser tab"):
        return ControlPlan(
            raw_command=raw_text,
            actions=[
                ControlAction(
                    ActionType.BROWSER_TAB_CLOSE,
                    {},
                    "Close browser tab",
                    RiskLevel.MEDIUM,
                    requires_confirmation=True,
                    confirmation_prompt="Close the active browser tab?",
                )
            ],
        )

    m_url = re.match(r"^(?:open|go\s+to|visit)\s+((?:https?://)?[a-z0-9\-]+(?:\.[a-z0-9\-]+)+\S*)$", low)
    if m_url:
        url = m_url.group(1)
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.BROWSER_OPEN_URL, {"url": url}, f"Open {url}", RiskLevel.MEDIUM)],
        )

    # Keyboard shortcuts & simple typing
    shortcut_aliases = {
        "copy": ("ctrl+c", "Copy selection (Ctrl+C)"),
        "paste": ("ctrl+v", "Paste clipboard (Ctrl+V)"),
        "select all": ("ctrl+a", "Select all (Ctrl+A)"),
        "undo": ("ctrl+z", "Undo (Ctrl+Z)"),
    }
    if low in shortcut_aliases:
        combo, desc = shortcut_aliases[low]
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.KEY_SHORTCUT, {"combo": combo}, desc, RiskLevel.LOW)],
        )
    if low in ("press enter", "hit enter"):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.KEY_PRESS, {"key": "enter"}, "Press Enter", RiskLevel.LOW)],
        )
    if low in ("press escape", "press esc"):
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.KEY_PRESS, {"key": "escape"}, "Press Escape", RiskLevel.LOW)],
        )
    m_type = re.match(r"^(?:type|write)\s+(.+)$", cleaned, re.IGNORECASE)
    if m_type:
        txt = m_type.group(1).strip().strip('"').strip("'")
        return ControlPlan(
            raw_command=raw_text,
            actions=[ControlAction(ActionType.KEY_TYPE, {"text": txt}, f"Type '{txt[:40]}'", RiskLevel.MEDIUM)],
        )

    # Open application (English + Hinglish + Hindi: "open Chrome", "WhatsApp kholo", "व्हाट्सएप खोलो")
    m_app = re.match(r"^(?:open|launch|start)\s+([a-z0-9 ._]{2,36})$", low)
    if not m_app:
        m_app = re.match(r"^(.{2,30}?)\s+(?:kholo|open\s+karo|chalu\s+karo|खोलो)$", clean_np, re.IGNORECASE)
    if m_app:
        app_name = m_app.group(1).strip()
        if app_name.lower() not in ("it", "this", "that", "file", "folder", "app"):
            if app_name.lower() in ("whatsapp", "व्हाट्सएप", "वट्सऐप"):
                return ControlPlan(
                    raw_command=raw_text,
                    actions=[ControlAction(ActionType.WHATSAPP_OPEN, {"allow_web_fallback": False}, "Open WhatsApp", RiskLevel.MEDIUM)],
                )
            return ControlPlan(
                raw_command=raw_text,
                actions=[ControlAction(ActionType.APP_OPEN, {"name": app_name}, f"Open {app_name}", RiskLevel.MEDIUM)],
            )

    return None
