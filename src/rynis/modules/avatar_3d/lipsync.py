"""Real-time phoneme/viseme lip-sync engine supporting English, Hinglish & Hindi (Devanagari).

Converts spoken text into a normalized Oculus/ARKit viseme timeline synchronized
directly with actual TTS playback progress (0.0..1.0). Returns neutral closed
mouth (`sil`, openness 0.0) whenever silent, paused, or stopped.
"""

from __future__ import annotations

from dataclasses import dataclass

# Oculus/Meta Viseme openness (jawOpen 0..1) and horizontal lip width (-1 round .. +1 wide)
VISEME_SHAPES: dict[str, tuple[float, float]] = {
    "sil": (0.00, 0.00),
    "PP": (0.04, -0.15),  # p, b, m / प फ ब भ म
    "FF": (0.14, 0.12),   # f, v / व
    "TH": (0.20, 0.08),   # th, dh / थ द ध
    "DD": (0.26, 0.05),   # t, d, n, l, r / त न ल र ट ड
    "kk": (0.34, -0.05),  # k, g / क ख ग घ
    "CH": (0.30, -0.25),  # ch, j, sh / च छ ज झ श ष
    "SS": (0.18, 0.25),   # s, z / स ज़
    "aa": (0.85, 0.05),   # a, aa / अ आ ा
    "E": (0.56, 0.48),    # e, ae / ए ऐ े ै
    "I": (0.38, 0.62),    # i, ee / इ ई ि ी
    "O": (0.68, -0.58),   # o, au / ओ औ ो ौ
    "U": (0.44, -0.78),   # u, oo / उ ऊ ु ू
}

# Hindi Devanagari character -> viseme
_DEVANAGARI_MAP: dict[str, str] = {
    "अ": "aa", "आ": "aa", "ा": "aa",
    "इ": "I", "ई": "I", "ि": "I", "ी": "I",
    "उ": "U", "ऊ": "U", "ु": "U", "ू": "U",
    "ए": "E", "ऐ": "E", "े": "E", "ै": "E",
    "ओ": "O", "औ": "O", "ो": "O", "ौ": "O",
    "क": "kk", "ख": "kk", "ग": "kk", "घ": "kk", "ङ": "kk",
    "च": "CH", "छ": "CH", "ज": "CH", "झ": "CH", "श": "CH", "ष": "CH",
    "ट": "DD", "ठ": "DD", "ड": "DD", "ढ": "DD", "ण": "DD",
    "त": "TH", "थ": "TH", "द": "TH", "ध": "TH", "न": "DD",
    "प": "PP", "फ": "FF", "ब": "PP", "भ": "PP", "म": "PP",
    "य": "I", "र": "DD", "ल": "DD", "व": "FF", "स": "SS", "ह": "aa",
    "्": "sil", "ं": "PP", "।": "sil",
}

_LATIN_DIGRAPHS: tuple[tuple[str, str], ...] = (
    ("aa", "aa"), ("ee", "I"), ("oo", "U"), ("ai", "E"), ("au", "O"),
    ("ou", "O"), ("ch", "CH"), ("sh", "CH"), ("th", "TH"), ("dh", "TH"),
    ("ph", "FF"), ("bh", "PP"), ("kh", "kk"), ("gh", "kk"), ("ng", "kk"),
)

_LATIN_MAP: dict[str, str] = {
    "a": "aa", "e": "E", "i": "I", "o": "O", "u": "U", "y": "I",
    "p": "PP", "b": "PP", "m": "PP",
    "f": "FF", "v": "FF", "w": "U",
    "t": "DD", "d": "DD", "n": "DD", "l": "DD", "r": "DD",
    "k": "kk", "g": "kk", "c": "kk", "q": "kk", "h": "aa",
    "j": "CH", "s": "SS", "z": "SS", "x": "SS",
}


@dataclass(frozen=True)
class VisemeFrame:
    viseme: str
    jaw_open: float  # 0.0..1.0
    lip_width: float  # -1.0 (rounded) .. +1.0 (wide)


_SILENCE = VisemeFrame("sil", 0.0, 0.0)


def text_to_viseme_sequence(text: str) -> list[str]:
    """Convert English, Hinglish, or Hindi Devanagari text into viseme tokens."""
    if not text or not text.strip():
        return []
    seq: list[str] = []
    i = 0
    low = text.lower()
    n = len(low)

    while i < n:
        ch = low[i]
        if ch in _DEVANAGARI_MAP:
            seq.append(_DEVANAGARI_MAP[ch])
            i += 1
            continue
        if ch in ".,!?;:—\n":
            seq.append("sil")
            seq.append("sil")
            i += 1
            continue
        if ch.isspace():
            seq.append("sil")
            i += 1
            continue
        if i + 1 < n:
            pair = low[i : i + 2]
            matched = next((v for dg, v in _LATIN_DIGRAPHS if dg == pair), None)
            if matched is not None:
                seq.append(matched)
                i += 2
                continue
        if ch in _LATIN_MAP:
            seq.append(_LATIN_MAP[ch])
        i += 1

    return seq


def sample_viseme(
    sequence: list[str],
    progress: float,
    *,
    is_speaking: bool,
    is_paused: bool = False,
) -> VisemeFrame:
    """Return exact interpolated VisemeFrame for current TTS playback progress."""
    if not is_speaking or is_paused or not sequence or progress <= 0.0 or progress >= 1.0:
        return _SILENCE

    pos = max(0.0, min(0.9999, float(progress))) * (len(sequence) - 1)
    idx = int(pos)
    nxt = min(len(sequence) - 1, idx + 1)
    frac = pos - idx

    v1 = VISEME_SHAPES.get(sequence[idx], (0.0, 0.0))
    v2 = VISEME_SHAPES.get(sequence[nxt], (0.0, 0.0))
    jaw = v1[0] + (v2[0] - v1[0]) * frac
    width = v1[1] + (v2[1] - v1[1]) * frac
    return VisemeFrame(sequence[idx], round(jaw, 3), round(width, 3))
