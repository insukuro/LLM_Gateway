"""Автономная проверка распознавания на синтетических документах."""

import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from extract import extract, parse_confidence
from PIL import Image, ImageDraw, ImageFont, UnidentifiedImageError
from pypdfium2 import PdfiumError


def mixed_page(image: Image.Image) -> bytes:
    """Создаём PDF с текстовым заголовком и независимым растровым слоем."""
    jpeg = BytesIO()
    image.save(jpeg, "JPEG")
    data = jpeg.getvalue()
    drawing = b"BT /F 18 Tf 10 260 Td (HEADER) Tj ET q 425 0 0 110 0 0 cm /Picture Do Q"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 450 300] /Contents 4 0 R "
        b"/Resources << /Font << /F 5 0 R >> /XObject << /Picture 6 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(drawing) + drawing + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /XObject /Subtype /Image /ColorSpace /DeviceRGB /BitsPerComponent 8 "
        b"/Filter /DCTDecode /Width %d /Height %d /Length %d >>\nstream\n"
        % (image.width, image.height, len(data))
        + data
        + b"\nendstream",
    ]
    doc = BytesIO(b"")
    doc.write(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(doc.tell())
        doc.write(b"%d 0 obj\n" % number + obj + b"\nendobj\n")
    start = doc.tell()
    doc.write(b"xref\n0 7\n0000000000 65535 f \n")
    for offset in offsets:
        doc.write(b"%010d 00000 n \n" % offset)
    doc.write(b"trailer << /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % start)
    return doc.getvalue()


def expect_rejection(path: Path) -> None:
    try:
        extract(path)
    except (ValueError, UnidentifiedImageError, BadZipFile, ParseError, PdfiumError):
        return
    raise AssertionError(f"Файл {path.name} должен быть отклонён")


def document(
    body: str = "<w:p><w:r><w:t>Пример</w:t></w:r></w:p>",
    *,
    pages: int | None = None,
    extra: tuple[str, bytes | str] | None = None,
) -> bytes:
    """Минимальный DOCX. Для проверки отказа можно добавить одну часть архива."""
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>",
        )
        if pages is not None:
            archive.writestr(
                "docProps/app.xml",
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                f"<Pages>{pages}</Pages></Properties>",
            )
        if extra:
            archive.writestr(*extra)
    return stream.getvalue()


def check_page_limit(doc: Path) -> None:
    def write(body: str, pages: int | None = None) -> None:
        doc.write_bytes(document(body, pages=pages))

    paragraph = "<w:p><w:r><w:t>Страница</w:t></w:r></w:p>"
    manual = '<w:p><w:r><w:br w:type="page"/><w:t>Страница</w:t></w:r></w:p>'
    before = "<w:p><w:pPr><w:pageBreakBefore/></w:pPr><w:r><w:t>Страница</w:t></w:r></w:p>"

    # Без метаданных оба вида разрыва должны ограничивать число страниц.
    for page in (manual, before):
        write(paragraph + page * 19)
        assert extract(doc).count("Страница") == 20
        write(paragraph + page * 20)
        expect_rejection(doc)

    # Метаданные и разрывы проверяем независимо, даже когда редактор их не обновил.
    write(paragraph + manual * 10 + before * 9, pages=20)
    assert extract(doc).count("Страница") == 20
    write(paragraph + manual * 10 + before * 10, pages=1)
    expect_rejection(doc)
    write(paragraph, pages=21)
    expect_rejection(doc)

    # Первый абзац, выключенные разрывы и переводы строк не добавляют страниц.
    for value in ("0", "false", "off"):
        disabled = before.replace("pageBreakBefore/", f'pageBreakBefore w:val="{value}"/')
        write(before * 20 + disabled + manual.replace(' w:type="page"', ""))
        assert extract(doc).count("Страница") == 22

    # Число абзацев не говорит о количестве страниц при автоматической вёрстке.
    write(paragraph * 2200)
    assert extract(doc).count("Страница") == 2200


def scan_image(text: str) -> Image.Image:
    image = Image.new("RGB", (850, 220), "white")
    font = ImageFont.truetype("DejaVuSans.ttf", 80)
    ImageDraw.Draw(image).text((65, 55), text, font=font, fill="black")

    return image


def check_confidence() -> None:
    assert parse_confidence("0") == 0
    assert parse_confidence("100") == 100
    # Даже с пустой очередью контейнер должен сразу сообщать о неверной настройке.
    for value in ("-1", "101", "nan", "private"):
        result = subprocess.run(
            [sys.executable, "worker.py"],
            env=dict(os.environ, OCR_CONFIDENCE=value),
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert result.returncode != 0 and "OCR_CONFIDENCE" in result.stderr
        assert "private" not in result.stderr


def run(root: Path) -> None:
    check_confidence()
    text = "HELLO WORLD"
    image = scan_image(text)
    for ext in ("png", "jpg", "jpeg", "pdf"):
        path = root / ("example." + ext)
        image.save(path)
        assert text in extract(path)

    mixed = root / "mixed.pdf"
    valid = mixed_page(image)
    mixed.write_bytes(valid[:-12])
    expect_rejection(mixed)
    mixed.write_bytes(valid.replace(b"startxref", b"brokenref"))
    expect_rejection(mixed)
    mixed.write_bytes(valid)
    layers = extract(mixed)
    assert "HEADER" in layers and text in layers
    mixed.write_bytes(mixed_page(Image.new("RGB", (300, 100), "white")))
    expect_rejection(mixed)

    txt = root / "example.txt"
    txt.write_text("Пример")
    assert extract(txt) == "Пример"

    doc = root / "example.docx"
    check_page_limit(doc)
    doc.write_bytes(document())
    assert extract(doc).strip() == "Пример"

    # Нельзя вернуть только основной текст, если вложение отсутствует или не распознано.
    blank = BytesIO()
    Image.new("RGB", (300, 100), "white").save(blank, "PNG")
    for extra in (
        ("word/vbaProject.bin", b""),
        ("word/oversized", b" " * (50 * 1024**2)),
        ("word/media/image.png", blank.getvalue()),
        (
            "word/_rels/document.xml.rels",
            '<Relationships><Relationship Id="a" Type="image" Target="media/missing.png"/></Relationships>',
        ),
    ):
        doc.write_bytes(document(extra=extra))
        expect_rejection(doc)

    for body in (
        "<w:t>обрыв",
        "<w:t>текст</w:t><w:blip/>",
        "<w:t>текст</w:t>" + '<w:br w:type="page"/>' * 20,
    ):
        doc.write_bytes(document(body))
        expect_rejection(doc)

    disguised = root / "wrong.png"
    image.save(disguised, format="TIFF")
    expect_rejection(disguised)

    large = root / "large.png"
    Image.new("1", (5000, 4001)).save(large)
    expect_rejection(large)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        run(Path(folder))
    print("TXT, DOCX, PDF, JPEG, PNG OK")
