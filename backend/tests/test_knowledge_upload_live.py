"""Check the public web proxy's on-disk request buffering and real DOCX parsing."""
from io import BytesIO
import time
from zipfile import ZipFile

import httpx

from test_compute_catalog_live import login
from test_compute_live import disposable_compute_users, pytestmark
from test_identity_live import success


def buffered_docx():
    package = BytesIO()
    with ZipFile(package, "w") as doc:
        doc.writestr("[Content_Types].xml", """
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""")
        doc.writestr("_rels/.rels", """
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""")
        doc.writestr("word/document.xml", """
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t>知识库上传缓冲验收</w:t></w:r></w:p></w:body></w:document>""")
        # Archive comments are valid padding and leave the parsed paragraph unchanged.
    with ZipFile(package, "a") as doc:
        doc.comment = b"x" * (20787 - len(package.getvalue()))
    return package.getvalue()


def test_docx_above_proxy_memory_buffer_can_be_previewed():
    document = buffered_docx()
    assert len(document) == 20787
    path = "knowledge-bases/uploads"
    with disposable_compute_users(1) as (user,), httpx.Client(
        base_url="http://192.168.11.7:18080/api/v1/", trust_env=False, timeout=15
    ) as api:
        headers = login(api, user)
        upload = success(api.post(path, headers=headers, files={"file": ("中文功能模块.docx", document)}), 200)
        upload_path = f"{path}/{upload['id']}"
        deadline = time.monotonic() + 90
        while upload["status"] in {"queued", "parsing"}:
            assert time.monotonic() < deadline, "Docling did not finish within 90s"
            time.sleep(.5)
            upload = success(api.get(upload_path, headers=headers), 200)
        assert upload["status"] == "ready", upload.get("error")
        preview = success(api.post(upload_path + "/preview", headers=headers, json={}), 200)
        assert any("知识库上传缓冲验收" in chunk["text"] for chunk in preview["chunks"])
