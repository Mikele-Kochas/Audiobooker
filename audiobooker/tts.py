from pathlib import Path
import re
from typing import List, Tuple
import asyncio

try:
    import pyttsx3
except Exception:
    pyttsx3 = None


CHAPTER_HEADER_REGEX = re.compile(r'^(?:ROZDZIAŁ|Rozdział|CHAPTER|Chapter)\b', re.IGNORECASE)


def split_into_chapters(text: str, method: str = 'header', chunk_size: int = 5000) -> List[Tuple[str, str]]:
    """Return list of (chapter_title, chapter_text).

    method: 'header' (default) - split on header regex; 'size' - split every chunk_size chars.
    """
    lines = text.splitlines()
    chapters = []
    if method == 'header':
        current_title = 'Introduction'
        current_lines = []
        for ln in lines:
            if CHAPTER_HEADER_REGEX.match(ln.strip()):
                # start new chapter
                if current_lines:
                    chapters.append((current_title, '\n'.join(current_lines).strip()))
                current_title = ln.strip()
                current_lines = []
            else:
                current_lines.append(ln)
        if current_lines:
            chapters.append((current_title, '\n'.join(current_lines).strip()))
        if chapters:
            return chapters
    # fallback to size-based splitting
    text = text.strip()
    if not text:
        return []
    chapters = []
    idx = 0
    i = 1
    while idx < len(text):
        part = text[idx:idx+chunk_size]
        chapters.append((f'Part {i}', part.strip()))
        idx += chunk_size
        i += 1
    return chapters


def normalize_text_for_tts(text: str) -> str:
    """Normalize extracted text for TTS:
    - Convert Windows newlines to \n
    - Collapse single newlines into spaces (to avoid long pauses at line breaks)
    - Preserve paragraph breaks (two or more consecutive newlines -> two newlines)
    """
    if not text:
        return text
    # normalize line endings
    t = text.replace('\r\n', '\n').replace('\r', '\n')
    # replace sequences of 3+ newlines with two newlines
    t = re.sub(r'\n{3,}', '\n\n', t)
    # collapse single newlines (those not part of double newline) into spaces
    # strategy: split by double-newline paragraphs, then for each paragraph collapse internal newlines
    parts = t.split('\n\n')
    parts = [re.sub(r'\n+', ' ', p).strip() for p in parts]
    return '\n\n'.join([p for p in parts if p])


def synthesize(text: str, out_path: Path, voice: str = None, speed: float = 0.0):
    """Synthesize text to MP3 using pyttsx3.

    speed: percentage change relative to default rate.
    """
    # normalize text to avoid long pauses at single line breaks
    text = normalize_text_for_tts(text)

    if pyttsx3 is None:
        raise RuntimeError('pyttsx3 is not installed')
    engine = pyttsx3.init()
    # set voice if name/id provided
    if voice:
        for v in engine.getProperty('voices'):
            if voice.lower() in v.name.lower() or voice.lower() in v.id.lower():
                engine.setProperty('voice', v.id)
                break
    # adjust rate
    try:
        base_rate = engine.getProperty('rate')
        new_rate = int(base_rate * (1 + (float(speed) / 100.0)))
        engine.setProperty('rate', new_rate)
    except Exception:
        pass
    out_str = str(out_path)
    print(f'PYTTSX3: saving to {out_str}')
    engine.save_to_file(text, out_str)
    engine.runAndWait()
    print(f'PYTTSX3: finished saving to {out_str}')
