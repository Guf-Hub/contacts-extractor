import csv
import io
import zipfile
from pathlib import Path

import pytest
from typer.testing import CliRunner

from contacts import (
    app,
    dedupe_lines,
    extract_dates,
    extract_emails,
    extract_phones,
    extract_socials,
    extract_urls,
    normalize_phone,
    read_file,
)

runner = CliRunner()

# Все номера, адреса и имена выдуманы.
TEXT = """
Иван, +7 (900) 000-00-01, ivan@example.com
Мария: 8 900 000 00 02, Maria.Petrova@Example.RU
офис 8 (495) 123-45-67, сайт https://example.ru/contacts.
повтор: 79000000001, ИНН 7700000000123
"""


def _office(path, inner_name, xml):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(inner_name, xml)


def _pdf(path, text):
    """Минимальный PDF с одной строкой текста."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    Path(path).write_bytes(bytes(out))


def test_extract_phones_normalizes_and_dedupes():
    assert extract_phones(TEXT) == ["+79000000001", "+79000000002", "+74951234567"]


def test_extract_mobiles_only():
    assert extract_phones(TEXT, mobile_only=True) == ["+79000000001", "+79000000002"]


def test_long_numbers_are_not_phones():
    assert extract_phones("ИНН 7700000000123, счёт 40702810000000000001") == []


@pytest.mark.parametrize(
    "raw",
    [
        "+7 (900) 000-00-01",
        "8-900-000-00-01",
        "8.900.000.00.01",
        "+7-900-000-0001",
        "tel.89000000001",
    ],
)
def test_russian_formats(raw):
    assert extract_phones(raw) == ["+79000000001"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+44 20 7946 0958", "+442079460958"),
        ("+1 (202) 555-0100", "+12025550100"),
        ("+49 30 1234567", "+49301234567"),
        ("+380 44 123 45 67", "+380441234567"),
        ("+375 (29) 123-45-67", "+375291234567"),
    ],
)
def test_foreign_phones(raw, expected):
    assert extract_phones(f"тел. {raw}, спасибо") == [expected]


def test_region_for_numbers_without_plus():
    assert extract_phones("Call (202) 555-0100", region="US") == ["+12025550100"]


def test_normalize_phone():
    assert normalize_phone("8 (900) 000-00-01") == "+79000000001"
    assert normalize_phone(79000000001) == "+79000000001"
    with pytest.raises(ValueError):
        normalize_phone("12345")


def test_extract_emails_case_insensitive_and_cyrillic():
    assert extract_emails(TEXT + " Info@Пример.рф") == [
        "ivan@example.com",
        "maria.petrova@example.ru",
        "info@пример.рф",
    ]


def test_extract_socials_links():
    text = (
        "Пишите в https://t.me/ivan_petrov или wa.me/79000000001, "
        "viber://chat?number=%2B79000000002, instagram.com/ivan.photo/, "
        "vk.com/id123, https://max.ru/u/ivan123, пост instagram.com/p/abc"
    )
    assert extract_socials(text) == [
        "telegram:ivan_petrov",
        "whatsapp:+79000000001",
        "viber:+79000000002",
        "instagram:ivan.photo",
        "vk:id123",
        "max:u/ivan123",
    ]


def test_extract_socials_handles():
    text = "Телеграм: @Ivan_Petrov, инстаграм @ivan.photo, просто @someone, почта a@example.com"
    assert extract_socials(text) == [
        "telegram:ivan_petrov",
        "instagram:ivan.photo",
        "handle:someone",
    ]


def test_extract_urls():
    text = "https://example.ru/a?b=1. Ещё www.example.com и example.org/page, почта a@example.ru"
    assert extract_urls(text) == ["https://example.ru/a?b=1", "www.example.com", "example.org/page"]


def test_url_at_start_of_text():
    # В старой версии ссылка в самом начале строки не находилась.
    assert extract_urls("https://example.ru") == ["https://example.ru"]


def test_extract_dates():
    text = "с 01.12.2026 по 12/31/2026, создано 2026-12-09T10:00:00Z"
    assert extract_dates(text) == ["01.12.2026"]
    assert extract_dates(text, "us") == ["12/31/2026"]
    assert extract_dates(text, "iso") == ["2026-12-09T10:00:00Z"]


def test_dedupe_lines_keeps_order(tmp_path):
    file = tmp_path / "list.txt"
    file.write_text("b\na\nb\nc\na\n", encoding="utf-8")
    assert dedupe_lines(str(file)) == 2
    assert file.read_text(encoding="utf-8") == "b\na\nc\n"


def test_read_pdf(tmp_path):
    _pdf(tmp_path / "cv.pdf", "Phone +7 900 000-00-04, mail cv@example.com")
    text = read_file(tmp_path / "cv.pdf")
    assert extract_phones(text) == ["+79000000004"]
    assert extract_emails(text) == ["cv@example.com"]


def test_folder_with_all_formats(tmp_path):
    nested = tmp_path / "резюме" / "2026"
    nested.mkdir(parents=True)
    (nested / "old.txt").write_bytes("Тел: 8 900 000-00-01".encode("cp1251"))
    # В Word номер разбит на два куска текста, как бывает после правок.
    _office(
        nested / "cv.docx",
        "word/document.xml",
        "<w:p><w:r><w:t>+7 900 </w:t></w:r><w:r><w:t>000-00-02</w:t></w:r></w:p>",
    )
    _office(tmp_path / "list.xlsx", "xl/worksheets/sheet1.xml", "<c><v>79000000003</v></c>")
    (tmp_path / "export.csv").write_text("name,phone\nПётр,+44 20 7946 0958\n", encoding="utf-8")
    _pdf(tmp_path / "scan.pdf", "+7 900 000-00-04")
    (tmp_path / "photo.jpg").write_bytes(b"89000000009")  # не текст, пропускается
    result = runner.invoke(app, ["phones", str(tmp_path)])
    # Файлы идут в порядке путей: export.csv, list.xlsx, scan.pdf, затем подпапка.
    assert result.stdout.split() == [
        "+442079460958",
        "+79000000003",
        "+79000000004",
        "+79000000002",
        "+79000000001",
    ]


def test_broken_file_is_skipped(tmp_path):
    (tmp_path / "broken.docx").write_bytes(b"not a zip")
    (tmp_path / "ok.txt").write_text("89000000001", encoding="utf-8")
    result = runner.invoke(app, ["phones", str(tmp_path)])
    assert result.stdout.split() == ["+79000000001"]
    assert "broken.docx" in result.stderr


def test_emails_from_folder(tmp_path):
    (tmp_path / "a.txt").write_text("ivan@example.com", encoding="utf-8")
    _office(tmp_path / "b.docx", "word/document.xml", "<w:t>maria@example.ru</w:t>")
    result = runner.invoke(app, ["emails", str(tmp_path)])
    assert result.stdout.split() == ["ivan@example.com", "maria@example.ru"]


def test_source_column(tmp_path):
    (tmp_path / "a.txt").write_text("89000000001", encoding="utf-8")
    (tmp_path / "b.txt").write_text("89000000001 89000000002", encoding="utf-8")
    result = runner.invoke(app, ["phones", "--source", str(tmp_path)])
    rows = list(csv.reader(io.StringIO(result.stdout)))
    assert rows[0] == ["phones", "file"]
    assert [(phone, Path(file).name) for phone, file in rows[1:]] == [
        ("+79000000001", "a.txt"),
        ("+79000000001", "b.txt"),
        ("+79000000002", "b.txt"),
    ]


def test_nothing_found_prints_nothing(tmp_path):
    (tmp_path / "a.txt").write_text("пусто", encoding="utf-8")
    result = runner.invoke(app, ["phones", str(tmp_path)])
    assert result.stdout == ""
