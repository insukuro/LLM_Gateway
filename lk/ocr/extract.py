"""Извлечение текста в изолированном процессе без сетевого доступа."""

import csv
import io
import os
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pypdfium2 as pdfium
from defusedxml import ElementTree
from PIL import Image

MAX_PIXELS = 20_000_000
MAX_PAGES = 20
MAX_UNPACKED = 50 * 1024**2
MIN_CONFIDENCE = float(os.getenv("OCR_CONFIDENCE", "70"))
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}
if not 0 <= MIN_CONFIDENCE <= 100:
    raise ValueError("OCR_CONFIDENCE должен быть от 0 до 100")


def require(condition: object) -> None:
    if not condition:
        raise ValueError("Документ нельзя обработать полностью")


def recognize(image: Image.Image) -> str:
    """Слова с низкой уверенностью делают ненадёжным весь результат."""
    require(image.width * image.height <= MAX_PIXELS)
    require(getattr(image, "n_frames", 1) == 1)

    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "PNG")
    process = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "rus+eng", "tsv"],
        input=buffer.getvalue(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=55,
        check=True,
    )

    # В TSV Tesseract только уровень 5 содержит слова с оценкой уверенности.
    lines: dict[tuple[str, ...], list[str]] = {}
    rows = csv.DictReader(
        io.StringIO(process.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    )
    for row in rows:
        if row["level"] != "5":
            continue
        require(float(row["conf"]) >= MIN_CONFIDENCE and row["text"].strip())
        line = (row["block_num"], row["par_num"], row["line_num"])
        lines.setdefault(line, []).append(row["text"])
    require(lines)
    return "\n".join(" ".join(words) for words in lines.values())


def read_image(source: Path | io.BytesIO, suffix: str) -> str:
    # Не даём Pillow автоматически выбрать другой декодер для переименованного файла.
    require(suffix in IMAGE_FORMATS)
    with Image.open(source, formats=[IMAGE_FORMATS[suffix]]) as image:
        return recognize(image)


def read_pdf(path: Path) -> str:
    parts: list[str] = []
    with pdfium.PdfDocument(path) as document:
        require(0 < len(document) <= MAX_PAGES)
        for page in document:
            layer = page.get_textpage().get_text_bounded().strip()
            images = list(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]))
            for image in images:
                width, height = image.get_px_size()
                require(width * height <= MAX_PIXELS)

            # У скана нет текстового слоя. Распознаём страницу целиком.
            if not layer:
                width, height = page.get_size()
                require(width * height * 9 <= MAX_PIXELS)
                parts.append(recognize(page.render(scale=3).to_pil()))
                continue

            parts.append(layer)
            # У смешанной страницы одного текстового слоя недостаточно.
            for image in images:
                parts.append(recognize(image.get_bitmap().to_pil()))
    return "\n".join(parts)


# Текст встречается также в колонтитулах и сносках.
DOCX_TEXT_PARTS = (
    "word/document.",
    "word/header",
    "word/footer",
    "word/footnotes",
    "word/endnotes",
)


def validate_archive(archive: ZipFile) -> None:
    names = archive.namelist()
    require("word/document.xml" in names and "[Content_Types].xml" in names)
    require(len(names) == len(set(names)))

    # Ограничиваем объём распакованных данных до первого чтения содержимого.
    require(sum(entry.file_size for entry in archive.infolist()) <= MAX_UNPACKED)
    require(b"macroenabled" not in archive.read("[Content_Types].xml").lower())

    for name in names:
        require(not name.lower().endswith(".bin"))
        require(not name.startswith("word/embeddings/"))


def read_text_part(xml: bytes, parts: list[str], page_breaks: int) -> int:
    """Считаем явные разрывы страниц во всех частях документа вместе."""
    for node in ElementTree.fromstring(xml).iter():
        tag = node.tag.split("}")[-1]
        require(tag not in {"object", "altChunk", "oleObject", "chart", "relIds"})

        if tag == "br" and any(
            key.endswith("}type") and value == "page" for key, value in node.attrib.items()
        ):
            page_breaks += 1
            require(page_breaks < MAX_PAGES)

        if tag == "t" and node.text:
            parts.append(node.text)
        elif tag in {"p", "br", "tab"}:
            parts.append("\n")
        elif tag == "blip":
            # Внешние картинки недоступны изолированному обработчику.
            require(not any(key.endswith("}link") for key in node.attrib))

    return page_breaks


def read_docx(path: Path) -> str:
    parts: list[str] = []
    page_breaks = 0

    with ZipFile(path) as archive:
        validate_archive(archive)
        for name in archive.namelist():
            if name.startswith(DOCX_TEXT_PARTS):
                page_breaks = read_text_part(archive.read(name), parts, page_breaks)
            elif name.startswith("word/media/") and not name.endswith("/"):
                image = io.BytesIO(archive.read(name))
                text = read_image(image, Path(name).suffix.lower())
                parts.extend(["\n", text, "\n"])
            elif name == "docProps/app.xml":
                # Число страниц от редактора может отсутствовать или устареть.
                for node in ElementTree.fromstring(archive.read(name)).iter():
                    if node.tag.endswith("}Pages"):
                        require(int(node.text) <= MAX_PAGES)

    return "".join(parts)


def extract(path: Path) -> str:
    match path.suffix:
        case ".txt":
            content = path.read_bytes().decode("utf-8-sig")
            require(all(ch.isprintable() or ch.isspace() for ch in content))
        case ".pdf":
            content = read_pdf(path)
        case ".docx":
            content = read_docx(path)
        case ".png" | ".jpg" | ".jpeg":
            content = read_image(path, path.suffix)
        case _:
            raise ValueError
    require(content.strip() and "\0" not in content)
    return content
