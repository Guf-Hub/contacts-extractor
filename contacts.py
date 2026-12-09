# /// script
# requires-python = ">=3.13"
# dependencies = ["phonenumbers", "pypdf", "typer"]
# ///
"""Поиск телефонов любых стран, email, ссылок и дат в тексте и файлах.

Как библиотека:  from contacts import extract_phones
Из консоли:      contacts phones resumes/ > phones.txt
"""

import csv
import re
import sys
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated

import phonenumbers
import typer
from phonenumbers import PhoneNumberFormat, PhoneNumberType
from pypdf import PdfReader

# Что читается при обходе папки. Word и Excel разбираются как zip с XML внутри.
TEXT_SUFFIXES = {".txt", ".csv", ".tsv", ".md", ".html", ".htm", ".json", ".xml", ".vcf", ".log"}
OFFICE_SUFFIXES = {".docx", ".xlsx"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | OFFICE_SUFFIXES | {".pdf"}
MOBILE_TYPES = {PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}", re.IGNORECASE)
_URL = re.compile(
    r"(?:https?://|www\.)[^\s<>\"']+|(?<![@\w.\-/])[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:ru|рф|com|org|net|io)\b[^\s<>\"']*",
    re.IGNORECASE,
)
# Ссылки на профили в мессенджерах и соцсетях: (сеть, шаблон, из которого берётся имя или номер).
_SOCIAL_LINKS = [
    ("telegram", r"(?:t\.me|telegram\.me|telegram\.dog)/([A-Za-z][A-Za-z0-9_]{4,31})\b"),
    ("whatsapp", r"(?:wa\.me/|api\.whatsapp\.com/send/?\?phone=)(?:%2B|\+)?(\d{8,15})"),
    ("viber", r"viber://(?:chat|add)\?number=(?:%2B|\+)?(\d{8,15})"),
    ("instagram", r"instagram\.com/([A-Za-z0-9_.]{1,30})"),
    ("vk", r"\bvk\.(?:com|ru)/([A-Za-z0-9_.]{2,64})"),
    ("max", r"\bmax\.ru/([A-Za-z0-9_\-/]{2,64})"),
]
_SOCIAL = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in _SOCIAL_LINKS]
_SOCIAL_SKIP = {"p", "reel", "reels", "explore", "accounts", "stories", "joinchat", "share"}
# Голое имя @username (не часть email). Сеть угадывается по слову перед ним.
_HANDLE = re.compile(r"(?<![\w.@])@([A-Za-z][A-Za-z0-9_.]{3,31})\b")
_HANDLE_HINTS = {
    "telegram": ("telegram", "телеграм", "tg", "тг"),
    "instagram": ("instagram", "инстаграм", "insta", "инста"),
}
_DATES = {
    "ru": re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{4}\b"),
    "us": re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b"),
    "iso": re.compile(
        r"\b\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?\b"
    ),
}


def _unique(items) -> list[str]:
    """Убирает повторы, сохраняя порядок первого появления."""
    return list(dict.fromkeys(items))


def normalize_phone(phone: str | int, region: str = "RU") -> str:
    """Приводит номер к международному виду E.164: "8 (900) 000-00-01" -> "+79000000001".

    region — страна для номеров без +, двухбуквенный код (RU, KZ, US, DE).
    Бросает ValueError, если номер не существует по плану нумерации страны.
    """
    try:
        number = phonenumbers.parse(str(phone), region)
    except phonenumbers.NumberParseException as error:
        raise ValueError(f"Не номер телефона: {phone!r}") from error
    if not phonenumbers.is_valid_number(number):
        raise ValueError(f"Такого номера не бывает: {phone!r}")
    return phonenumbers.format_number(number, PhoneNumberFormat.E164)


def extract_phones(text: str, region: str = "RU", mobile_only: bool = False) -> list[str]:
    """Все существующие номера из текста в виде E.164 (+79000000001), без повторов.

    Номера с + распознаются для любой страны, без + считаются номерами страны region.
    mobile_only=True оставляет только мобильные.
    """
    return _unique(
        phonenumbers.format_number(match.number, PhoneNumberFormat.E164)
        for match in phonenumbers.PhoneNumberMatcher(text, region)
        if not mobile_only or phonenumbers.number_type(match.number) in MOBILE_TYPES
    )


def _social_value(network: str, value: str) -> str:
    return f"+{value}" if network in ("whatsapp", "viber") else value.rstrip("./").lower()


def _handle_network(text: str, start: int, previous_end: int) -> str:
    # Смотрим только на текст после предыдущего @имени, иначе "инстаграм @a, @b" подпишет оба.
    before = text[max(previous_end, start - 30) : start].lower()
    for network, hints in _HANDLE_HINTS.items():
        if any(hint in before for hint in hints):
            return network
    return "handle"


def extract_socials(text: str) -> list[str]:
    """Профили в мессенджерах и соцсетях в виде "сеть:имя", без повторов.

    Ссылки: Telegram (t.me), WhatsApp (wa.me), Viber (viber://), Instagram, VK, MAX (max.ru).
    Голое @имя подписывается telegram или instagram, если сеть названа рядом перед ним,
    иначе handle. Номера WhatsApp и Viber приводятся к виду +79000000001.
    """
    found = [  # (позиция в тексте, "сеть:имя"), чтобы вернуть в порядке появления
        (match.start(), f"{network}:{_social_value(network, match[1])}")
        for network, pattern in _SOCIAL
        for match in pattern.finditer(text)
        if match[1].lower() not in _SOCIAL_SKIP
    ]
    previous_end = 0
    for match in _HANDLE.finditer(text):
        network = _handle_network(text, match.start(), previous_end)
        found.append((match.start(), f"{network}:{match[1].lower()}"))
        previous_end = match.end()
    return _unique(item for _, item in sorted(found))


def extract_emails(text: str) -> list[str]:
    """Все email из текста в нижнем регистре, без повторов."""
    return _unique(match.lower() for match in _EMAIL.findall(text))


def extract_urls(text: str) -> list[str]:
    """Ссылки из текста: с протоколом, с www и голые домены вида example.ru/path."""
    return _unique(match.rstrip(".,;:!?)") for match in _URL.findall(text))


def extract_dates(text: str, style: str = "ru") -> list[str]:
    """Даты в виде строк. style: "ru" (31.12.2026), "us" (12/31/2026) или "iso" (2026-12-31)."""
    return _unique(_DATES[style].findall(text))


def read_file(path: str | Path) -> str:
    """Текст файла: PDF, Word и Excel разбираются, остальное читается как UTF-8 или windows-1251.

    Сканы в PDF текста не содержат, для них нужно распознавание (OCR).
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    if suffix in OFFICE_SUFFIXES:
        with zipfile.ZipFile(path) as archive:
            xml = " ".join(
                archive.read(name).decode("utf-8", errors="replace")
                for name in archive.namelist()
                if name.startswith(("word/", "xl/")) and name.endswith(".xml")
            )
        # Теги заменяются пробелом, лишние пробелы схлопываются: иначе номер, разбитый
        # в Word на куски, не распознаётся.
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml))
    data = path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1251", errors="replace")


def iter_files(paths: list[str]) -> Iterator[Path]:
    """Файлы из списка; папки обходятся рекурсивно, берутся только известные форматы."""
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            yield from sorted(
                p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
            )
        else:
            yield path


def scan(paths: list[str], extract: Callable[[str], list[str]]) -> Iterator[tuple[str, Path]]:
    """Пары (значение, файл). Битый или зашифрованный файл пропускается с предупреждением."""
    for file in iter_files(paths):
        try:
            text = read_file(file)
        except Exception as error:  # один плохой файл не должен останавливать обход папки
            print(f"Пропущен {file}: {error}", file=sys.stderr)
            continue
        for item in extract(text):
            yield item, file


def dedupe_lines(path: str) -> int:
    """Удаляет повторяющиеся строки в файле, порядок сохраняется. Возвращает число удалённых."""
    file = Path(path)
    lines = file.read_text(encoding="utf-8").splitlines(keepends=True)
    unique = _unique(lines)
    file.write_text("".join(unique), encoding="utf-8")
    return len(lines) - len(unique)


def _print(items: list[str]) -> None:
    for item in items:
        print(item)


Paths = Annotated[
    list[Path] | None,
    typer.Argument(
        help="Файлы и папки (с подпапками). Без них читается stdin.", show_default=False
    ),
]
Region = Annotated[str, typer.Option(help="Страна для номеров без +, код ISO: RU, KZ, US…")]
Source = Annotated[bool, typer.Option("--source", help="CSV: значение и файл, где оно найдено.")]

app = typer.Typer(
    help="Достаёт телефоны, email и профили мессенджеров из TXT, CSV, Word, Excel и PDF.",
    no_args_is_help=True,
    add_completion=False,
)


def _run(
    what: str, extract: Callable[[str], list[str]], paths: list[Path] | None, source: bool
) -> None:
    if not paths:
        _print(extract(sys.stdin.read()))
    elif source:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow([what, "file"])
        writer.writerows(scan(paths, extract))
    else:
        _print(_unique(item for item, _ in scan(paths, extract)))


@app.command()
def phones(paths: Paths = None, region: Region = "RU", source: Source = False) -> None:
    """Телефоны в формате E.164."""
    _run("phones", lambda text: extract_phones(text, region), paths, source)


@app.command()
def mobiles(paths: Paths = None, region: Region = "RU", source: Source = False) -> None:
    """Только мобильные номера."""
    _run("mobiles", lambda text: extract_phones(text, region, mobile_only=True), paths, source)


@app.command()
def emails(paths: Paths = None, source: Source = False) -> None:
    """Адреса email."""
    _run("emails", extract_emails, paths, source)


@app.command()
def socials(paths: Paths = None, source: Source = False) -> None:
    """Telegram, WhatsApp, Viber, Instagram, VK, MAX."""
    _run("socials", extract_socials, paths, source)


@app.command()
def urls(paths: Paths = None, source: Source = False) -> None:
    """Ссылки."""
    _run("urls", extract_urls, paths, source)


@app.command()
def dates(paths: Paths = None, source: Source = False) -> None:
    """Даты вида 31.12.2026."""
    _run("dates", extract_dates, paths, source)


if __name__ == "__main__":
    app()
