import re

CLEANING_VERSION = "1.0.0"


def clean_text(text: str) -> str:
    """Normalize layout whitespace without stripping punctuation or technical tokens."""
    text = (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u00a0", " ")
        .replace("\u200b", "")
    )
    text = "\n".join(
        re.sub(r"[\t\f\v ]+", " ", line).strip() for line in text.split("\n")
    )
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
