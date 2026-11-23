"""Small pictures for the guided player.

Each picture is a seated desk scene for one step. The drawings stay in
the player HTML so a student can see what to do while the words are on
screen. They are illustrations, not photos.
"""

from __future__ import annotations

from xml.sax.saxutils import escape


def figure_svg(figure_id: str) -> str:
    """Return the drawing for one guide step, or the ready pose."""
    title, marks = _SCENES.get(figure_id, _SCENES["ready"])
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 220 150" '
        f'role="img" aria-label="{escape(title)}">{_SCENE}{marks}</svg>'
    )


# Chair, desk edge, and a seated figure. Action marks are drawn on top.
_SCENE = (
    '<rect x="18" y="108" width="184" height="8" rx="3" fill="#2c3544"/>'
    '<path d="M58 78 h14 v40 h-14z M148 78 h14 v40 h-14z" fill="#3d4a5c"/>'
    '<path d="M70 116 h80 v16 h-16 v-8 h-48 v8 h-16z" fill="#4c5b70"/>'
    '<rect x="86" y="58" width="48" height="52" rx="14" fill="#8ab6ff"/>'
    '<circle cx="110" cy="40" r="16" fill="#f2d3b5"/>'
    '<path d="M92 108 h16 l-6 22 h-10z M112 108 h16 l6 22 h-10z" fill="#9db7d8"/>'
)


def _mark(*parts: str) -> str:
    return "".join(parts)


_ARROW = "stroke:#f2c14e;stroke-width:4;fill:none;stroke-linecap:round"

_SCENES = {
    "ready": (
        "Sit tall and wait for the picture to change",
        _mark(
            '<path d="M78 78 h-16 M142 78 h16" stroke="#d5deea" stroke-width="6" stroke-linecap="round"/>'
        ),
    ),
    "inhale": (
        "Breathe in through your nose while sitting tall",
        _mark(
            f'<path d="M110 18 v18 M102 28 l8-10 8 10" {_ARROW}/>',
            '<circle cx="110" cy="78" r="8" fill="#7be3a3"/>',
        ),
    ),
    "sip": (
        "Sip in a little more air",
        _mark(
            f'<path d="M110 22 v10 M106 28 l4-6 4 6" {_ARROW}/>',
            '<circle cx="110" cy="74" r="5" fill="#7be3a3"/>',
        ),
    ),
    "exhale": (
        "Breathe out slowly",
        _mark(
            f'<path d="M110 34 v16 M102 42 l8 10 8-10" {_ARROW}/>',
        ),
    ),
    "hold": (
        "Hold the breath gently with hands still",
        _mark(
            '<rect x="70" y="84" width="14" height="8" rx="3" fill="#f2d3b5"/>',
            '<rect x="136" y="84" width="14" height="8" rx="3" fill="#f2d3b5"/>',
            '<path d="M96 24 h28" stroke="#f2c14e" stroke-width="4" stroke-linecap="round"/>',
        ),
    ),
    "neck_shoulder_stretch:0": (
        "Turn your head left, then right",
        _mark(
            f'<path d="M78 40 h28 M132 40 h18 M78 40 l8-6 M78 40 l8 6 M150 40 l-8-6 M150 40 l-8 6" {_ARROW}/>',
        ),
    ),
    "neck_shoulder_stretch:1": (
        "Tip one ear toward your shoulder",
        _mark(
            '<path d="M110 24 l14 16" stroke="#f2c14e" stroke-width="4" stroke-linecap="round"/>',
            '<circle cx="124" cy="44" r="4" fill="#f2c14e"/>',
        ),
    ),
    "neck_shoulder_stretch:2": (
        "Roll your shoulders up, back, and down",
        _mark(
            '<path d="M64 70 a18 18 0 1 1 18 16" stroke="#f2c14e" stroke-width="4" fill="none"/>',
            '<path d="M156 70 a18 18 0 1 0 -18 16" stroke="#f2c14e" stroke-width="4" fill="none"/>',
        ),
    ),
    "seated_stretch:0": (
        "Sit tall and drop your shoulders",
        _mark(
            f'<path d="M110 16 v16 M102 26 l8-8 8 8" {_ARROW}/>',
            '<path d="M70 86 v12 M150 86 v12" stroke="#f2c14e" stroke-width="4" stroke-linecap="round"/>',
        ),
    ),
    "seated_stretch:1": (
        "Reach one arm up and lean gently to the side",
        _mark(
            '<path d="M78 70 v-36" stroke="#f2c14e" stroke-width="6" stroke-linecap="round"/>',
            '<circle cx="78" cy="28" r="6" fill="#f2d3b5"/>',
            '<path d="M96 36 l-10 8" stroke="#f2c14e" stroke-width="3"/>',
        ),
    ),
    "seated_stretch:2": (
        "Twist slowly each way, hips staying in the chair",
        _mark(
            f'<path d="M128 70 h36 M156 70 l-8-6 M156 70 l-8 6" {_ARROW}/>',
            '<path d="M86 118 h48" stroke="#f2c14e" stroke-width="4" stroke-linecap="round"/>',
        ),
    ),
    "seated_energizer:0": (
        "Press both feet down",
        _mark(
            '<ellipse cx="86" cy="136" rx="14" ry="6" fill="#f2c14e"/>',
            '<ellipse cx="134" cy="136" rx="14" ry="6" fill="#f2c14e"/>',
        ),
    ),
    "seated_energizer:1": (
        "Roll your shoulders back",
        _mark(
            '<path d="M62 84 q16-20 28 0" stroke="#f2c14e" stroke-width="4" fill="none"/>',
            '<path d="M158 84 q-16-20 -28 0" stroke="#f2c14e" stroke-width="4" fill="none"/>',
        ),
    ),
    "seated_energizer:2": (
        "Two quick breaths in, then one long breath out",
        _mark(
            f'<path d="M92 20 v12 M84 26 l8-8 8 8" {_ARROW}/>',
            f'<path d="M128 20 v12 M120 26 l8-8 8 8" {_ARROW}/>',
            f'<path d="M110 78 v14 M102 86 l8 8 8-8" {_ARROW}/>',
        ),
    ),
    "seated_energizer:3": (
        "Open and close your hands, then rest them",
        _mark(
            '<circle cx="62" cy="92" r="8" fill="none" stroke="#f2c14e" stroke-width="3"/>',
            '<circle cx="158" cy="92" r="8" fill="none" stroke="#f2c14e" stroke-width="3"/>',
        ),
    ),
    "eye_rest:0": (
        "Look past the screen at something far away",
        _mark(
            '<rect x="168" y="28" width="28" height="22" rx="3" fill="#7be3a3"/>',
            f'<path d="M126 38 h36" {_ARROW}/>',
        ),
    ),
    "eye_rest:1": (
        "Blink slowly five times",
        _mark(
            '<path d="M98 38 h10 M122 38 h10" stroke="#243044" stroke-width="3" stroke-linecap="round"/>',
        ),
    ),
    "eye_rest:2": (
        "Soften your jaw and drop your shoulders",
        _mark(
            '<path d="M104 50 h12" stroke="#243044" stroke-width="2" stroke-linecap="round"/>',
            '<path d="M72 86 v14 M148 86 v14" stroke="#f2c14e" stroke-width="4" stroke-linecap="round"/>',
        ),
    ),
    "eye_rest:3": (
        "Look back at your work",
        _mark(
            '<rect x="150" y="88" width="36" height="24" rx="3" fill="#d5deea"/>',
            f'<path d="M126 48 l28 40" {_ARROW}/>',
        ),
    ),
    "five_finger_breathing:0": (
        "Hold one hand up, palm facing you",
        _mark(
            '<path d="M156 96 v-40" stroke="#f2d3b5" stroke-width="8" stroke-linecap="round"/>',
            '<circle cx="156" cy="48" r="10" fill="#f2d3b5"/>',
            '<path d="M148 46 v-14 M156 42 v-16 M164 46 v-14" stroke="#f2d3b5" stroke-width="3" stroke-linecap="round"/>',
        ),
    ),
    "five_finger_breathing:1": (
        "Place a finger at the bottom of your thumb",
        _mark(
            '<path d="M150 96 v-28" stroke="#f2d3b5" stroke-width="8" stroke-linecap="round"/>',
            '<circle cx="168" cy="78" r="5" fill="#f2c14e"/>',
        ),
    ),
    "five_finger_breathing:2": (
        "Breathe in tracing up the thumb, and out tracing down",
        _mark(
            f'<path d="M150 96 v-36" {_ARROW}/>',
            '<circle cx="150" cy="52" r="5" fill="#f2c14e"/>',
        ),
    ),
    "five_finger_breathing:3": (
        "Trace each finger the same way",
        _mark(
            '<path d="M140 96 v-20 M150 96 v-28 M160 96 v-24 M170 96 v-16" stroke="#f2c14e" stroke-width="3" stroke-linecap="round"/>',
        ),
    ),
    "squeeze_and_release:0": (
        "Make two tight fists",
        _mark(
            '<circle cx="64" cy="90" r="9" fill="#f2d3b5" stroke="#f2c14e" stroke-width="3"/>',
            '<circle cx="156" cy="90" r="9" fill="#f2d3b5" stroke="#f2c14e" stroke-width="3"/>',
        ),
    ),
    "squeeze_and_release:1": (
        "Breathe out and open your hands",
        _mark(
            '<path d="M52 90 h24 M156 90 h24 M64 82 v16 M168 82 v16" stroke="#f2c14e" stroke-width="3" stroke-linecap="round"/>',
        ),
    ),
    "squeeze_and_release:2": (
        "Lift your shoulders, hold, then drop them",
        _mark(
            f'<path d="M70 88 v-16 M150 88 v-16 M62 78 l8-6 8 6 M142 78 l8-6 8 6" {_ARROW}/>',
        ),
    ),
    "squeeze_and_release:3": (
        "Press your feet down, then let them rest",
        _mark(
            '<ellipse cx="86" cy="136" rx="14" ry="6" fill="#d5deea"/>',
            '<ellipse cx="134" cy="136" rx="14" ry="6" fill="#f2c14e"/>',
        ),
    ),
    "notice_three_things:0": (
        "Name three things you can see",
        _mark(
            '<circle cx="156" cy="36" r="6" fill="#7be3a3"/>',
            '<circle cx="176" cy="58" r="6" fill="#f2c14e"/>',
            '<circle cx="160" cy="78" r="6" fill="#8ab6ff"/>',
        ),
    ),
    "notice_three_things:1": (
        "Notice two sounds",
        _mark(
            '<path d="M150 40 q10 8 0 16" stroke="#f2c14e" stroke-width="3" fill="none"/>',
            '<path d="M162 32 q16 16 0 32" stroke="#f2c14e" stroke-width="3" fill="none"/>',
        ),
    ),
    "notice_three_things:2": (
        "Notice the chair under you",
        _mark(
            '<path d="M78 124 h64" stroke="#f2c14e" stroke-width="5" stroke-linecap="round"/>',
        ),
    ),
    "worry_on_paper:0": (
        "Take a small piece of paper",
        _mark(
            '<rect x="150" y="70" width="32" height="40" rx="2" fill="#f7f1df"/>',
        ),
    ),
    "worry_on_paper:1": (
        "Write or draw the thought on the paper",
        _mark(
            '<rect x="146" y="68" width="36" height="42" rx="2" fill="#f7f1df"/>',
            '<path d="M154 82 h18 M154 92 h14 M170 64 l10 10" stroke="#243044" stroke-width="2"/>',
        ),
    ),
    "worry_on_paper:2": (
        "Fold the paper and set it aside",
        _mark(
            '<path d="M168 78 l16 20 h-28z" fill="#f7f1df"/>',
            f'<path d="M150 70 h-20" {_ARROW}/>',
        ),
    ),
    "worry_on_paper:3": (
        "Take one slow breath, then look back at your work",
        _mark(
            f'<path d="M110 18 v14 M102 26 l8-8 8 8" {_ARROW}/>',
            '<rect x="154" y="92" width="32" height="20" rx="2" fill="#d5deea"/>',
        ),
    ),
}
