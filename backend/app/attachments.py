"""Validate and store a manual attachment without opening or extracting it."""
import base64
import binascii
import hashlib
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from sqlalchemy import func, select

from .models import Attachment, Message
from .schemas import AttachmentInfo, Upload

MAX_BYTES = 20 * 1024 * 1024
OFFICE = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml"}


def matches_extension(ext: str, content: bytes) -> bool:
    if ext in (".jpg", ".jpeg"):
        return content.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".pdf":
        return content.startswith(b"%PDF-")
    if ext in OFFICE and content.startswith(b"PK\x03\x04"):
        try:
            with ZipFile(BytesIO(content)) as archive:
                return all(name in archive.NameToInfo for name in ("[Content_Types].xml", OFFICE[ext]))
        except (BadZipFile, UnicodeError, ValueError, NotImplementedError):
            return False
    return False


def decode(upload: Upload) -> bytes:
    name = upload.filename
    if any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name) or name.strip() != name:
        raise HTTPException(422, "请使用不含路径和特殊字符的文件名")
    if len(upload.encoded) > 4 * ((MAX_BYTES + 2) // 3):
        raise HTTPException(413, "单个附件不能超过 20 MB")
    try:
        content = base64.b64decode(upload.encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise HTTPException(422, "附件编码错误，请重新选择文件") from error
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "单个附件不能超过 20 MB")
    if not content or not matches_extension(Path(name).suffix.lower(), content):
        raise HTTPException(422, "附件为空或格式不符，请选择 JPG、PNG、PDF、DOCX 或 XLSX")
    return content


def attach(db, uid, message_id, filename, content):
    key = hashlib.sha256(content).hexdigest()
    db.add(Attachment(user_id=uid, message_id=message_id, file_key=key, filename=filename,
                      state="ready", content=content))


def metadata(db, uid, nid):
    # A single query for the whole notice; no binary data in detail responses.
    rows = db.execute(select(Attachment.message_id, Attachment.id, Attachment.filename,
                             func.length(Attachment.content)).join(
        Message, Message.id == Attachment.message_id
    ).where(Attachment.user_id == uid, Message.user_id == uid,
            Message.notice_id == nid).order_by(Attachment.id))
    result = {}
    for mid, aid, filename, size in rows:
        result.setdefault(mid, []).append(AttachmentInfo(id=aid, filename=filename, size=size))
    return result


def download(db, uid, aid):
    row = db.execute(select(Attachment.filename, Attachment.content).where(
        Attachment.user_id == uid, Attachment.id == aid, Attachment.content.is_not(None)
    )).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到附件")
    return row
