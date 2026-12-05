"""Plan filename changes and apply them without replacing existing files."""

from __future__ import annotations

import os
import re
import stat
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_NAME = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", re.I)
NUMBER = re.compile(r"(\d+)")


@dataclass(frozen=True)
class Rules:
    find: str = ""
    replace: str = ""
    prefix: str = ""
    suffix: str = ""
    case: str = "keep"
    start: int | None = None
    width: int = 3

    def apply(self, filename: str, index: int) -> str:
        stem, extension = os.path.splitext(filename)
        if self.find:
            stem = stem.replace(self.find, self.replace)
        if self.case == "lower":
            stem = stem.lower()
        elif self.case == "upper":
            stem = stem.upper()
        stem = f"{self.prefix}{stem}{self.suffix}"
        if self.start is not None:
            stem = f"{self.start + index:0{self.width}d}_{stem}"
        return f"{stem}{extension}"


@dataclass(frozen=True)
class Stamp:
    device: int
    inode: int
    size: int
    modified_ns: int

    @classmethod
    def read(cls, path: Path) -> Stamp:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f"«{path.name}» больше не является обычным файлом")
        return cls(info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


@dataclass(frozen=True)
class Change:
    source: Path
    target: Path
    stamp: Stamp

    def reverse(self) -> Change:
        return Change(self.target, self.source, self.stamp)


@dataclass(frozen=True)
class PreviewRow:
    change: Change
    proposed_name: str
    problem: str = ""


class BatchError(OSError):
    def __init__(self, cause: OSError, remaining: tuple[Change, ...]) -> None:
        super().__init__(str(cause))
        self.remaining = remaining


def natural_key(name: str) -> tuple:
    parts = NUMBER.split(name.casefold())
    return tuple(int(part) if i % 2 else part for i, part in enumerate(parts)), name


def invalid_name(name: str) -> bool:
    return (
        not name
        or name.endswith((".", " "))
        or bool(INVALID_NAME.search(name))
        or bool(RESERVED_NAME.fullmatch(name.partition(".")[0].rstrip()))
        or len(name.encode("utf-16-le", errors="surrogatepass")) > 510
    )


def build_preview(folder: Path, extensions: frozenset[str], rules: Rules) -> list[PreviewRow]:
    entries = sorted(folder.iterdir(), key=lambda path: natural_key(path.name))
    occupied = Counter(path.name.casefold() for path in entries)
    candidates = (
        path for path in entries
        if not path.is_symlink() and path.is_file()
        and (not extensions or path.suffix.casefold() in extensions)
    )
    proposals = [
        (path, rules.apply(path.name, index))
        for index, path in enumerate(candidates)
    ]
    destinations = Counter(name.casefold() for _, name in proposals)

    result = []
    for path, after in proposals:
        before = path.name
        target_key = after.casefold()
        problem = ""
        if invalid_name(after):
            problem = "Недопустимое имя"
        elif before != after:
            if destinations[target_key] > 1:
                problem = "Повтор имени в списке"
            elif occupied[target_key] > int(before.casefold() == target_key):
                problem = "Имя уже занято"
        target = path if problem else folder / after
        result.append(PreviewRow(Change(path, target, Stamp.read(path)), after, problem))
    return result


def _validate(change: Change, names: Counter[str]) -> None:
    if Stamp.read(change.source) != change.stamp:
        raise OSError(f"Файл «{change.source.name}» изменился после предпросмотра")
    before = change.source.name.casefold()
    after = change.target.name.casefold()
    if names[after] > int(before == after):
        raise FileExistsError(f"Имя «{change.target.name}» уже занято")


def _move(change: Change) -> None:
    if Stamp.read(change.source) != change.stamp:
        raise OSError(f"Файл «{change.source.name}» изменился")
    if os.name == "nt":
        # Windows rename fails when another entry already occupies the destination.
        change.source.rename(change.target)
        return

    # Linking reserves the destination atomically on POSIX. A plain rename
    # could replace a file created between validation and the move.
    os.link(change.source, change.target, follow_symlinks=False)
    try:
        change.source.unlink()
    except OSError:
        change.target.unlink()
        raise


def apply_batch(changes: tuple[Change, ...]) -> None:
    if not changes:
        return

    names = Counter(path.name.casefold() for path in changes[0].source.parent.iterdir())
    for change in changes:
        _validate(change, names)

    completed: list[Change] = []
    try:
        for change in changes:
            _move(change)
            completed.append(change)
    except OSError as cause:
        remaining = []
        for change in reversed(completed):
            try:
                _move(change.reverse())
            except OSError:
                remaining.append(change)
        raise BatchError(cause, tuple(reversed(remaining))) from cause
