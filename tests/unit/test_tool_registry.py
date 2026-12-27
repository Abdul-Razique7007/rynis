"""Unit tests for the validated PC ToolRegistry & Gemini function-calling loop."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.modules.ai_brain.providers.base import ConversationTurn
from rynis.modules.ai_brain.providers.gemini_provider import GeminiProvider
from rynis.modules.computer_control.engine import PCControlEngine
from rynis.modules.computer_control.tool_registry import PC_TOOL_DECLARATIONS, ToolRegistry
from rynis.modules.safety.gate import SafetyGate


class TestToolRegistryAndFunctionCalling(unittest.TestCase):
    def test_declarations_contain_no_shell_tools(self) -> None:
        names = {d["name"] for d in PC_TOOL_DECLARATIONS}
        self.assertIn("open_application", names)
        self.assertIn("type_text", names)
        self.assertIn("click_mouse", names)
        self.assertIn("scroll_mouse", names)
        self.assertIn("open_folder", names)
        self.assertIn("search_files", names)
        for forbidden in ("run_shell", "execute_command", "bash", "powershell", "cmd"):
            self.assertNotIn(forbidden, names)

    def test_registry_blocks_unknown_tools_and_off_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gate = SafetyGate(approved_roots=[Path(tmp)])
            engine = PCControlEngine(gate)
            reg = ToolRegistry(engine)

            unknown = reg.execute("run_arbitrary_shell", {"cmd": "whoami"})
            self.assertFalse(unknown["ok"])
            self.assertIn("not an approved", unknown["message"])

            blocked = reg.execute("open_application", {"name": "notepad"})
            self.assertFalse(blocked["ok"])
            self.assertIn("OFF", blocked["message"])

            bad_args = reg.execute("move_mouse", {"x": "bad", "y": 100})
            self.assertFalse(bad_args["ok"])

            # Closing window requires confirmation callback returning True
            gate.set_control_enabled(True)
            denied = reg.execute(
                "window_control",
                {"action": "close"},
                confirmation_callback=lambda _p: False,
            )
            self.assertFalse(denied["ok"])
            self.assertIn("denied", denied["message"].lower())

    def test_gemini_function_calling_loop_preserves_thought_signature(self) -> None:
        provider = GeminiProvider(key_env_name="RYNIS_NONEXISTENT_KEY")
        provider._require_key = lambda: "fake-test-key"  # type: ignore[method-assign]

        seen_payloads: list[dict[str, Any]] = []
        responses = [
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {
                                    "functionCall": {"name": "open_application", "args": {"name": "notepad"}},
                                    "thoughtSignature": "sig_abc123",
                                }
                            ],
                        }
                    }
                ]
            },
            {
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": "Notepad opened and verified."}],
                        }
                    }
                ]
            },
        ]

        def _fake_post(*, model: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
            seen_payloads.append(payload)
            return responses.pop(0)

        provider._post_json = _fake_post  # type: ignore[method-assign]

        tool_events: list[str] = []
        res = provider.generate(
            turns=[ConversationTurn(role="user", text="Please open Notepad")],
            system_instruction="sys",
            model="gemini-3.5-flash-lite",
            enable_web_search=False,
            tool_declarations=PC_TOOL_DECLARATIONS,
            tool_executor=lambda name, args: {"ok": True, "verified": True, "tool": name, "message": "Opened Notepad."},
            on_tool_event=lambda name, _a, _r: tool_events.append(name),
        )
        self.assertEqual(res.text, "Notepad opened and verified.")
        self.assertEqual(tool_events, ["open_application"])
        self.assertEqual(len(res.tool_calls), 1)
        # Verify thoughtSignature from round 1 was preserved in round 2 contents
        round2_model_part = seen_payloads[1]["contents"][1]["parts"][0]
        self.assertEqual(round2_model_part["thoughtSignature"], "sig_abc123")
        # Verify functionResponse was sent back to Gemini
        round2_fn_resp = seen_payloads[1]["contents"][2]["parts"][0]["functionResponse"]
        self.assertEqual(round2_fn_resp["name"], "open_application")
        self.assertTrue(round2_fn_resp["response"]["result"]["ok"])


if __name__ == "__main__":
    unittest.main()
