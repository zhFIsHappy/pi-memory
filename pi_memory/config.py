import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

MIN_CHUNK_CHARS = 1000


class ConfigError(Exception):
    pass


@dataclass
class ModelSpec:
    model: str
    thinking: str


@dataclass
class Config:
    notes_dir: Path
    sessions_dir: Path
    state_dir: Path
    runner: str
    claude_command: List[str]
    pi_command: List[str]
    reader: ModelSpec
    judge: ModelSpec
    chunk_chars: int
    audit_every: int
    wiki_dir: Optional[Path] = None
    old_after_days: int = 60


def config_path() -> Path:
    if os.environ.get("MEM_CONFIG"):
        return Path(os.environ["MEM_CONFIG"]).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "pi-memory" / "config.json"


def vault_wiki(notes_dir: Path) -> Optional[Path]:
    """Wiki/ at the root of the Obsidian vault that holds the notes, if they are in one."""
    for folder in [notes_dir] + list(notes_dir.parents):
        if (folder / ".obsidian").is_dir():
            return folder / "Wiki"
    return None


def load_config(path: Optional[Path] = None) -> Config:
    path = Path(path).expanduser() if path else config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError("Config file not found: %s" % path)
    except ValueError as e:
        raise ConfigError("Config file is not valid JSON: %s (%s)" % (path, e))

    def command(key, default):
        return [os.path.expanduser(part) for part in data.get(key, default)]

    try:
        config = Config(
            notes_dir=Path(data["notes_dir"]).expanduser(),
            sessions_dir=Path(data["sessions_dir"]).expanduser(),
            state_dir=Path(data["state_dir"]).expanduser(),
            runner=data["runner"],
            claude_command=command("claude_command", ["claude"]),
            pi_command=command("pi_command", ["pi"]),
            reader=ModelSpec(data["reader"]["model"], data["reader"]["thinking"]),
            judge=ModelSpec(data["judge"]["model"], data["judge"]["thinking"]),
            chunk_chars=int(data["chunk_chars"]),
            audit_every=int(data["audit_every"]),
            old_after_days=int(data.get("old_after_days", 60)),
        )
        config.wiki_dir = Path(data["wiki_dir"]).expanduser() if data.get("wiki_dir") \
            else vault_wiki(config.notes_dir)
    except KeyError as e:
        raise ConfigError("Config file is missing %s: %s" % (e.args[0], path))
    if config.runner not in ("claude", "pi"):
        raise ConfigError("runner must be claude or pi, not %s" % config.runner)
    if config.wiki_dir and config.wiki_dir.resolve() == config.notes_dir.resolve():
        raise ConfigError("wiki_dir must not be the same folder as notes_dir: %s" % config.wiki_dir)
    if config.chunk_chars < MIN_CHUNK_CHARS:
        raise ConfigError("chunk_chars must be at least %d, not %d" % (MIN_CHUNK_CHARS, config.chunk_chars))
    return config


def check_folders(config: Config) -> None:
    """A mistyped folder must not look like an empty one."""
    for key in ("notes_dir", "sessions_dir"):
        if not getattr(config, key).is_dir():
            raise ConfigError("%s in the config does not exist: %s" % (key, getattr(config, key)))
