"""Извлечение текста в изолированном процессе без сетевого доступа."""

import csv
import io
import os
import posixpath
import subprocess
from pathlib import Path
from urllib.parse import unquote
from xml.etree.ElementTree import Element
from zipfile import ZipFile

import pypdfium2 as pdfium
from defusedxml import ElementTree
from PIL import Image

MAX_PIXELS = 20_000_000
MAX_PAGES = 20
MAX_UNPACKED = 50 * 1024**2
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}


def parse_confidence(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise ValueError("OCR_CONFIDENCE должен быть числом от 0 до 100") from None
    if not 0 <= value <= 100:
        raise ValueError("OCR_CONFIDENCE должен быть от 0 до 100")
    return value


MIN_CONFIDENCE = parse_confidence(os.getenv("OCR_CONFIDENCE", "70"))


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
    # PDFium может восстановить обрезанный документ. Частичный текст нам не подходит.
    raw = path.read_bytes()
    require(raw.startswith(b"%PDF-") and raw.rstrip().endswith(b"%%EOF"))
    with pdfium.PdfDocument(raw) as document:
        require(0 < len(document) <= MAX_PAGES)
        require(pdfium.raw.FPDF_DocumentHasValidCrossReferenceTable(document))
        require(pdfium.raw.FPDF_GetSecurityHandlerRevision(document) == -1)
        require(pdfium.raw.FPDFDoc_GetAttachmentCount(document) == 0)
        require(pdfium.raw.FPDFDoc_GetJavaScriptActionCount(document) == 0)
        require(pdfium.raw.FPDF_GetFormType(document) == 0)
        for page in document:
            layer = page.get_textpage().get_text_bounded().strip()
            require("\ufffd" not in layer)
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
    entries = archive.infolist()
    require(sum(entry.file_size for entry in entries) <= MAX_UNPACKED)
    names = {entry.filename.casefold() for entry in entries}
    require(len(names) == len(entries))
    for entry in entries:
        name = entry.filename.casefold()
        require(not entry.flag_bits & 1)
        require(not name.startswith(("/", "word/embeddings/", "word/activex/")))
        require("\\" not in name and ".." not in name.split("/"))
        require(not name.endswith(".bin"))
    # Проверяем CRC даже у частей, из которых не извлекаем текст.
    require(archive.testzip() is None)
    require(
        {"word/document.xml", "[Content_Types].xml", "_rels/.rels"}
        <= set(archive.namelist())
    )
    types = ElementTree.fromstring(archive.read("[Content_Types].xml"))
    main_type = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
    )
    main = []
    for node in types:
        mime = node.get("ContentType", "").lower()
        require("macroenabled" not in mime and "vba" not in mime)
        if node.get("PartName") == "/word/document.xml":
            main.append(mime)
    require(main == [main_type])


def relationships(archive: ZipFile, name: str) -> set[str]:
    """Рисунок должен ссылаться на существующий файл внутри того же DOCX."""
    directory, filename = posixpath.split(name)
    rels = posixpath.join(directory, "_rels", filename + ".rels")
    if rels not in archive.namelist():
        require(bool(name))
        return set()

    images = set()
    ids = set()
    main = False
    for node in ElementTree.fromstring(archive.read(rels)):
        identity = node.get("Id")
        require(identity and identity not in ids)
        ids.add(identity)
        kind = node.get("Type", "").split("/")[-1]
        if node.get("TargetMode") == "External":
            # Видимый текст гиперссылки читаем из XML, сам адрес не открываем.
            require(kind == "hyperlink")
            continue
        target = unquote(node.get("Target", ""))
        path = posixpath.normpath(posixpath.join(directory, target)).lstrip("/")
        if kind == "officeDocument":
            main = path == "word/document.xml"
        if kind == "image":
            require(path.startswith("word/media/") and path in archive.namelist())
            images.add(identity)
        require(kind not in {"oleObject", "package", "vbaProject", "aFChunk"})
    if not name:
        require(main)
    return images


def attributes(node: Element) -> dict[str, str]:
    """Возвращаем имена атрибутов без пространства имён XML."""
    return {key.split("}")[-1]: value for key, value in node.items()}


def check_page_breaks(body: Element) -> None:
    """Считаем явные разрывы в основном тексте без вёрстки документа."""
    pages = 1
    for br in body.iterfind(".//{*}br"):
        if attributes(br).get("type") == "page":
            pages += 1
            require(pages <= MAX_PAGES)

    # Первый абзац уже начинается на новой странице.
    for index, paragraph in enumerate(body.iterfind(".//{*}p")):
        before = paragraph.find("{*}pPr/{*}pageBreakBefore")
        if index == 0 or before is None:
            continue
        # Пустой элемент включает разрыв. Явное отключение отменяет его.
        if attributes(before).get("val") not in {"0", "false", "off"}:
            pages += 1
            require(pages <= MAX_PAGES)


def read_text_part(xml: bytes, parts: list[str], images: set[str], *, main: bool) -> None:
    root = ElementTree.fromstring(xml)
    if main:
        body = root.find("{*}body")
        require(root.tag.endswith("}document") and body is not None)
        check_page_breaks(body)

    for node in root.iter():
        tag = node.tag.split("}")[-1]
        require(tag not in {"object", "altChunk", "oleObject", "chart", "relIds"})

        if tag == "t" and node.text:
            parts.append(node.text)
        elif tag in {"p", "br", "tab"}:
            parts.append("\n")
        elif tag in {"blip", "imagedata"}:
            attrs = attributes(node)
            require("link" not in attrs)
            require(attrs.get("embed" if tag == "blip" else "id") in images)


def read_docx(path: Path) -> str:
    parts: list[str] = []
    with ZipFile(path) as archive:
        validate_archive(archive)
        relationships(archive, "")
        for name in archive.namelist():
            if name.startswith(DOCX_TEXT_PARTS) and name.endswith(".xml"):
                read_text_part(
                    archive.read(name),
                    parts,
                    relationships(archive, name),
                    main=name == "word/document.xml",
                )
            elif name.startswith("word/media/") and not name.endswith("/"):
                image = io.BytesIO(archive.read(name))
                text = read_image(image, Path(name).suffix.lower())
                parts.extend(["\n", text, "\n"])
            elif name == "docProps/app.xml":
                # Редактор мог сохранить устаревшее число страниц. Проверяем его
                # отдельно, чтобы не прибавлять к нему уже учтённые разрывы.
                properties = ElementTree.fromstring(archive.read(name))
                for pages in properties.iterfind("{*}Pages"):
                    require(0 <= int(pages.text or "") <= MAX_PAGES)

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
