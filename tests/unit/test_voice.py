"""Unit tests for RYNIS Step 3 Voice Engine & Wake Word modules."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from rynis.core.backend import RynisBackend
from rynis.core.config import load_config
from rynis.core.models import TTSProviderType, VoiceConfig, VoiceLanguage, VoiceMode, VoiceRole
from rynis.modules.voice_engine.audio_io import list_input_devices
from rynis.modules.voice_engine.profiles import (
    detect_windows_sapi_voices,
    format_edge_pitch,
    format_edge_rate,
    format_edge_volume,
    parse_voice_switch_command,
    resolve_voice,
)
from rynis.modules.voice_engine.stt.google_stt import contains_devanagari
from rynis.modules.voice_engine.tts.edge_tts_provider import EdgeTTSProvider
from rynis.modules.wake_word.detector import WakeWordDetector


class TestVoiceAndWakeWord(unittest.TestCase):
    def test_wake_word_matching_and_trailing_command(self) -> None:
        detector = WakeWordDetector(cooldown_seconds=2.0)
        m1 = detector.detect("Hey RYNIS open notepad", now=10.0)
        self.assertIsNotNone(m1)
        assert m1 is not None
        self.assertEqual(m1.trailing_text, "open notepad")

        # Cooldown blocks immediate re-trigger
        self.assertIsNone(detector.detect("Hey RYNIS test", now=10.5))

        # Phonetic variation matches after cooldown
        m2 = detector.detect("hey rinas what time", now=13.0)
        self.assertIsNotNone(m2)
        assert m2 is not None
        self.assertEqual(m2.trailing_text, "what time")

        # Hindi Devanagari wake phrase matches
        m3 = detector.detect("हे रायनिस सुनो", now=16.0)
        self.assertIsNotNone(m3)

        # Unrelated phrase does not trigger
        self.assertIsNone(detector.detect("hello world good morning", now=20.0))

    def test_hindi_script_voice_auto_selection(self) -> None:
        self.assertTrue(contains_devanagari("नमस्ते रायनिस"))
        self.assertFalse(contains_devanagari("Namaste RYNIS"))
        self.assertEqual(
            EdgeTTSProvider.pick_voice_for_text("नमस्ते दोस्त", "en-IN-NeerjaNeural"),
            "hi-IN-SwaraNeural",
        )
        self.assertEqual(
            EdgeTTSProvider.pick_voice_for_text("नमस्ते दोस्त", "en-IN-PrabhatNeural"),
            "hi-IN-MadhurNeural",
        )
        self.assertEqual(
            EdgeTTSProvider.pick_voice_for_text("Hello dost", "en-IN-NeerjaNeural"),
            "en-IN-NeerjaNeural",
        )

    def test_voice_config_persistence_and_transcript(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.yaml"
            backend = RynisBackend(settings_path=settings)
            backend.update_voice(
                language=VoiceLanguage.HINDI,
                tts_provider=TTSProviderType.WINDOWS_SAPI,
                wake_word_enabled=True,
                muted=True,
                vad_threshold=0.025,
            )
            backend.submit_voice_transcript(
                text="नमस्ते RYNIS",
                language="hi-IN",
                provider="Google Web Speech",
            )
            self.assertEqual(len(backend.chat_history), 3)

            reloaded = load_config(settings_path=settings)
            self.assertEqual(reloaded.voice.language, VoiceLanguage.HINDI)
            self.assertEqual(reloaded.voice.tts_provider, TTSProviderType.WINDOWS_SAPI)
            self.assertTrue(reloaded.voice.wake_word_enabled)
            self.assertTrue(reloaded.voice.muted)
            self.assertAlmostEqual(reloaded.voice.vad_threshold, 0.025)

    def test_microphone_enumeration_does_not_crash(self) -> None:
        devices = list_input_devices()
        self.assertIsInstance(devices, list)

    def test_dual_voice_routing_and_swap(self) -> None:
        cfg = VoiceConfig(voice_mode=VoiceMode.DUAL)
        sys_v = resolve_voice(cfg, role=VoiceRole.SYSTEM, text="System alert")
        conv_v = resolve_voice(cfg, role=VoiceRole.CONVERSATIONAL, text="Hello there")
        self.assertEqual(sys_v.gender, "male")
        self.assertEqual(conv_v.gender, "female")
        self.assertNotEqual(sys_v.neural_voice_id, conv_v.neural_voice_id)

        # Devanagari auto-routes to Hindi neural voices matching resolved gender
        hi_sys = resolve_voice(cfg, role=VoiceRole.SYSTEM, text="सिस्टम अलर्ट")
        hi_conv = resolve_voice(cfg, role=VoiceRole.CONVERSATIONAL, text="नमस्ते दोस्त")
        self.assertEqual(hi_sys.neural_voice_id, "hi-IN-MadhurNeural")
        self.assertEqual(hi_conv.neural_voice_id, "hi-IN-SwaraNeural")

        # Male-only / Female-only modes override role routing
        male_cfg = VoiceConfig(voice_mode=VoiceMode.MALE)
        self.assertEqual(resolve_voice(male_cfg, role=VoiceRole.CONVERSATIONAL).gender, "male")
        female_cfg = VoiceConfig(voice_mode=VoiceMode.FEMALE)
        self.assertEqual(resolve_voice(female_cfg, role=VoiceRole.SYSTEM).gender, "female")

    def test_spoken_voice_switch_commands(self) -> None:
        self.assertEqual(parse_voice_switch_command("switch to male voice"), "male")
        self.assertEqual(parse_voice_switch_command("ladki ki aawaz"), "female")
        self.assertEqual(parse_voice_switch_command("use both voices please"), "dual")
        self.assertEqual(parse_voice_switch_command("दोनों आवाज"), "dual")
        self.assertEqual(parse_voice_switch_command("swap voices"), "swap")
        self.assertIsNone(parse_voice_switch_command("what is the weather today"))

    def test_edge_tts_tuning_formatters_and_sapi_discovery(self) -> None:
        self.assertEqual(format_edge_rate(15), "+15%")
        self.assertEqual(format_edge_rate(-20), "-20%")
        self.assertEqual(format_edge_pitch(6), "+6Hz")
        self.assertEqual(format_edge_pitch(-8), "-8Hz")
        self.assertEqual(format_edge_volume(100), "+0%")
        self.assertEqual(format_edge_volume(75), "-25%")
        voices = detect_windows_sapi_voices()
        self.assertIsInstance(voices, list)

    def test_multi_voice_persistence_and_swap_roles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.yaml"
            backend = RynisBackend(settings_path=settings)
            backend.set_voice_mode(VoiceMode.DUAL)
            backend.update_voice(
                male_voice="hi-IN-MadhurNeural",
                female_voice="hi-IN-SwaraNeural",
                speech_speed=15,
                speech_pitch=-4,
                speech_volume=80,
            )
            backend.swap_dual_voice_roles()
            reloaded = load_config(settings_path=settings)
            self.assertEqual(reloaded.voice.voice_mode, VoiceMode.DUAL)
            self.assertEqual(reloaded.voice.male_voice, "hi-IN-MadhurNeural")
            self.assertEqual(reloaded.voice.female_voice, "hi-IN-SwaraNeural")
            self.assertEqual(reloaded.voice.dual_system_gender, "female")
            self.assertEqual(reloaded.voice.dual_conversational_gender, "male")
            self.assertEqual(reloaded.voice.speech_speed, 15)
            self.assertEqual(reloaded.voice.speech_pitch, -4)
            self.assertEqual(reloaded.voice.speech_volume, 80)


if __name__ == "__main__":
    unittest.main()
