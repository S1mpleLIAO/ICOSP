"""Local-only Docling conversion. Persist the task identifier before polling."""
import json
import os
import time
from pathlib import Path
from uuid import UUID

import httpx

from icosp.core.errors import ApiError
from .content import sections


def parse(upload, save_task):
    filename = upload["filename"]
    suffix = Path(filename).suffix.lower()
    task = upload["task_id"]
    with httpx.Client(base_url=os.getenv("ICOSP_DOCLING_URL", "http://127.0.0.1:15001"), trust_env=False, timeout=40) as client:
        if not task:
            original = bytes(upload["original"])
            if suffix == ".txt":
                try:
                    original.decode("utf-8-sig")
                except UnicodeDecodeError:
                    raise ApiError(422, "KNOWLEDGE_TEXT_ENCODING", "TXT 文件请使用 UTF-8 编码") from None
            # Docling's Markdown backend also reads UTF-8 plain text.
            target = "input" + (".md" if suffix == ".txt" else suffix)
            response = client.post("/v1/convert/file/async", files={"files": (target, original)},
                                   data={"to_formats": "json", "include_images": "false"})
            response.raise_for_status()
            task = str(UUID(response.json()["task_id"]))
            save_task(task)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            response = client.get(f"/v1/status/poll/{task}")
            response.raise_for_status()
            status = response.json()["task_status"]
            if status == "success":
                with client.stream("GET", f"/v1/result/{task}") as result:
                    result.raise_for_status()
                    data = bytearray()
                    for block in result.iter_bytes(chunk_size=65536):
                        data.extend(block)
                        if len(data) > 32 * 1024 * 1024:
                            raise ApiError(413, "KNOWLEDGE_PARSE_TOO_LARGE", "解析结果超过 32 MiB，请拆分文件")
                    return sections(json.loads(data)["document"]["json_content"], suffix == ".pdf")
            if status not in {"pending", "started"}:
                raise ApiError(422, "KNOWLEDGE_PARSE_FAILED", "Docling 未能完整解析文档，请检查文件后重试")
            time.sleep(1)
    raise ApiError(504, "KNOWLEDGE_PARSE_TIMEOUT", "Docling 解析超时，请稍后重试")
