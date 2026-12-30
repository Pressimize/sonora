"""Split long text for an engine that speaks at most 30 seconds per call."""

import re

# After ! ? … ; or after a full stop that does not follow a digit ("12. Oktober") and starts a new sentence.
_SENTENCE_END = re.compile(r"(?<=[!?…;])\s+|(?<=[^\d\s]\.)\s+(?=[A-ZÄÖÜ\"„“(])")


def split_text(text: str, limit: int) -> list[str]:
    """Chunks of at most `limit` characters, cut at sentences, then commas, then spaces."""
    text = " ".join(text.split())
    pieces: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        while len(sentence) > limit:
            cut = max(sentence.rfind(", ", 0, limit) + 1, 0) or sentence.rfind(" ", 0, limit + 1)
            if cut <= 0:
                cut = limit
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            pieces.append(sentence)
    chunks: list[str] = []
    for piece in pieces:
        if chunks and len(chunks[-1]) + 1 + len(piece) <= limit:
            chunks[-1] += " " + piece
        else:
            chunks.append(piece)
    return chunks


def halve(text: str) -> tuple[str, str] | None:
    """Two parts cut at the space nearest the middle; None if the text is too short to divide."""
    spaces = [match.start() for match in re.finditer(" ", text)]
    if len(text) < 40 or not spaces:
        return None
    cut = min(spaces, key=lambda position: abs(position - len(text) / 2))
    return text[:cut], text[cut + 1:]
