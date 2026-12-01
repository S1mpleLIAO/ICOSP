"""Docling reading order, source-aware character chunks and Chinese/identifier lexemes."""
import re
from itertools import groupby

from icosp.core.errors import ApiError


def sections(document, pdf):
    nodes = {item["self_ref"]: item for records in document.values() if isinstance(records, list)
             for item in records if isinstance(item, dict) and "self_ref" in item}
    result = []
    chapter = ""
    visited = set()
    pending = list(reversed(document["body"]["children"]))
    while pending:
        ref = pending.pop().get("$ref")
        if ref in visited or ref not in nodes:
            continue
        visited.add(ref)
        node = nodes[ref]
        pending.extend(reversed(node.get("children", [])))
        value = node.get("text") or ""
        if node.get("label") == "table":
            rows = {}
            for cell in node.get("data", {}).get("table_cells", []):
                rows.setdefault(cell.get("start_row_offset_idx", 0), []).append(cell.get("text", ""))
            value = "\n".join(" | ".join(cells) for cells in rows.values())
        value = value.replace("\x00", "").strip()
        if not value:
            continue
        if node.get("label") in {"section_header", "title"}:
            chapter = value[:500]
        prov = node.get("prov") or []
        page = prov[0].get("page_no") if pdf and prov else None
        result.append({"chapter": chapter, "page": page, "text": value})
    if not result:
        raise ApiError(422, "KNOWLEDGE_EMPTY_DOCUMENT", "文档中未解析到可索引的文字")
    if sum(len(row["text"]) for row in result) > 4_000_000:
        raise ApiError(413, "KNOWLEDGE_DOCUMENT_TOO_LONG", "文档解析后过长，请拆分后上传")
    return result


URL_EMAIL = re.compile(
    r"(?:https?://|www\.)[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+"
    r"|(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", re.I
)


def clean(value, normalize_whitespace, remove_urls_emails):
    if remove_urls_emails:
        value = URL_EMAIL.sub("", value)
    if normalize_whitespace:
        value = value.replace("\r\n", "\n").replace("\r", "\n")
        value = re.sub(r"[^\S\n]+", " ", value)
        value = re.sub(r" *\n *", "\n", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def chunks(sections, chunk_size, chunk_overlap, separator="\n\n", normalize_whitespace=True, remove_urls_emails=False):
    size, overlap = chunk_size, chunk_overlap
    result = []
    for (chapter, page), group in groupby(sections, key=lambda s: (s["chapter"], s["page"])):
        value = "\n\n".join(item["text"] for item in group)
        value = clean(value, normalize_whitespace, remove_urls_emails)
        chapter = clean(chapter, normalize_whitespace, remove_urls_emails)
        start = 0
        while start < len(value):
            stop = min(start + size, len(value))
            if stop < len(value):
                # Prefer the configured separator, then a sentence or word boundary.
                low = start + max(size // 2, overlap + 1)
                preferred = value.rfind(separator, start + overlap, stop)
                if preferred >= start + overlap:
                    stop = preferred + len(separator)
                else:
                    boundary = max(value.rfind(c, low, stop) for c in "\n。！？；.!? ")
                    if boundary >= low:
                        stop = boundary + 1
            content = value[start:stop].strip()
            if content:
                result.append({"position": len(result) + 1, "chapter": chapter, "page": page, "text": content})
                if len(result) > 10000:
                    raise ApiError(422, "KNOWLEDGE_TOO_MANY_CHUNKS", "分段超过一万段，请增大分段长度或减小重叠")
            if stop == len(value):
                break
            start = stop - overlap
    if not result:
        raise ApiError(422, "KNOWLEDGE_EMPTY_DOCUMENT", "清洗后未保留可索引的文字，请调整清洗设置")
    return result


WORDS = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002fa1f]+|[a-z0-9]+(?:[-_./:][a-z0-9]+)*", re.I)


def terms(value, *, query=False):
    words = []
    for match in WORDS.finditer(value.lower()):
        word = match.group()
        if ord(word[0]) > 127:
            if not query or len(word) == 1:
                words.extend(word)
            words.extend(word[i:i + 2] for i in range(len(word) - 1))
        else:
            words.append(word)
            if not query:
                words.extend(re.findall(r"[a-z0-9]+", word) if not word.isalnum() else [])
    # Encode complete identifiers as simple-parser lexemes, including punctuation.
    encoded = ["t" + word[:128].encode().hex() for word in words]
    return " | ".join(dict.fromkeys(encoded)) if query else " ".join(encoded)
