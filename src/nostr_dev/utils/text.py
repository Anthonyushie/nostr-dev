"""Text helpers for content written by strangers."""

import unicodedata


def single_line(text: str) -> str:
    """Collapse text to one line, without the control characters that can drive a terminal."""
    visible = "".join(
        character
        for character in text
        if character.isspace() or unicodedata.category(character) != "Cc"
    )
    return " ".join(visible.split())
