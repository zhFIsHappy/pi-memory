"""Shared checks on what a model returns: are the fields there, does the quote really occur."""
import re
from typing import Callable, List

from . import runner
from .config import Config, ModelSpec


def norm(text: str) -> str:
    return re.sub(r"[\s*`]+", "", text)


def field(item: dict, key: str) -> str:
    value = item.get(key)
    return value if isinstance(value, str) else "" if value is None else str(value)


def quoted(item: dict, key: str, source: str) -> bool:
    """Whether the item's quote occurs in source, which is already normalised."""
    quote = norm(field(item, key))
    return bool(quote) and quote in source


def overlap(a: str, b: str) -> bool:
    x, y = norm(a), norm(b)
    return bool(x and y) and (x in y or y in x)


def ask_complete(ask, cfg: Config, spec: ModelSpec, system: str, prompt: str,
                 complete: Callable[[dict], bool]) -> List[dict]:
    """Valid JSON with the wrong fields is bad output too: retry once, never pass it on."""
    for attempt in range(2):
        items = ask(cfg, spec, system, prompt)
        if all(complete(i) for i in items):
            return items
    raise runner.ModelError("The model returned incomplete items twice: %s" % str(items)[:200])


def clean_title(text: str) -> str:
    """A name that works as a file name and inside an Obsidian link."""
    return " ".join(re.sub(r'[\\/:*?"<>|#^\[\]\s]+', " ", text).split()).strip(". ")[:60].strip()
