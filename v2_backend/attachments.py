"""Safe extraction and validation for chatbot attachments."""
from __future__ import annotations

import base64
import binascii
import io
import zipfile
from xml.etree import ElementTree

from fastapi import HTTPException

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_FILES = 3
MAX_EXTRACTED_CHARS = 20000
ALLOWED = {
    "image/jpeg": {".jpg", ".jpeg"},
    "image/png": {".png"},
    "image/webp": {".webp"},
    "application/pdf": {".pdf"},
    "text/plain": {".txt", ".algo"},
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {".docx"},
}


def prepare_attachments(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return Gemini image parts and extracted document text."""
    images: list[dict] = []
    documents: list[dict] = []
    total = 0
    if len(items) > MAX_FILES:
        raise HTTPException(status_code=413, detail="Tu peux joindre au maximum 3 fichiers par message.")
    for item in items:
        name = str(item.get("name") or "fichier").replace("\\", "/").split("/")[-1][:120]
        mime = str(item.get("mime_type") or "").lower()
        extension = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        # Browsers often report custom .algo files as application/octet-stream.
        # Treat that extension as plain text before validating and extracting it.
        if extension == ".algo" and mime == "application/octet-stream":
            mime = "text/plain"
        if mime not in ALLOWED or extension not in ALLOWED[mime]:
            raise HTTPException(status_code=415, detail=f"Format non accepté : {name}. Utilise JPG, PNG, WEBP, PDF, TXT ou DOCX.")
        try:
            raw = base64.b64decode(item.get("data", ""), validate=True)
        except (binascii.Error, ValueError, TypeError):
            raise HTTPException(status_code=400, detail=f"Le fichier {name} est invalide.")
        if not raw or len(raw) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail=f"{name} est vide ou dépasse 4 Mo.")
        total += len(raw)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=413, detail="La taille totale des fichiers dépasse 8 Mo.")
        if mime == "image/jpeg" and not raw.startswith(b"\\xff\\xd8\\xff"):
            raise HTTPException(status_code=415, detail=f"Le contenu de {name} ne correspond pas à une image JPEG.")
        if mime == "image/png" and not raw.startswith(b"\\x89PNG\\r\\n\\x1a\\n"):
            raise HTTPException(status_code=415, detail=f"Le contenu de {name} ne correspond pas à une image PNG.")
        if mime == "image/webp" and not (len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"):
            raise HTTPException(status_code=415, detail=f"Le contenu de {name} ne correspond pas à une image WEBP.")
        if mime.startswith("image/"):
            images.append({"mime_type": mime, "data": base64.b64encode(raw).decode("ascii"), "name": name})
        elif mime == "text/plain":
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise HTTPException(status_code=400, detail=f"Impossible de lire le texte de {name}. Enregistre-le en UTF-8.")
            documents.append({"name": name, "text": text[:MAX_EXTRACTED_CHARS]})
        elif mime == "application/pdf":
            if b"%PDF-" not in raw[:1024]:
                raise HTTPException(status_code=415, detail=f"Le contenu de {name} ne correspond pas à un PDF.")
            try:
                from pypdf import PdfReader
                reader = PdfReader(io.BytesIO(raw))
                if reader.is_encrypted:
                    raise ValueError("PDF protégé")
                if len(reader.pages) > 40:
                    raise ValueError("PDF trop long")
                text = "\n".join(page.extract_text() or "" for page in reader.pages)
            except Exception:
                raise HTTPException(status_code=422, detail=f"Je n'arrive pas à lire le texte de {name}. Essaie un PDF non protégé ou une photo.")
            documents.append({"name": name, "text": text[:MAX_EXTRACTED_CHARS]})
            # Also pass the original PDF to Gemini so scanned/image-only pages can be understood.
            images.append({"mime_type": mime, "data": base64.b64encode(raw).decode("ascii"), "name": name})
        else:
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    entries = archive.infolist()
                    if len(entries) > 1000 or sum(part.file_size for part in entries) > 16 * 1024 * 1024:
                        raise ValueError("Document décompressé trop volumineux")
                    if "[Content_Types].xml" not in archive.namelist():
                        raise ValueError("Archive DOCX invalide")
                    document_part = archive.getinfo("word/document.xml")
                    if document_part.file_size > 8 * 1024 * 1024:
                        raise ValueError("Document décompressé trop volumineux")
                    xml = ElementTree.fromstring(archive.read("word/document.xml"))
                ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
                text = "\n".join("".join(node.itertext()) for node in xml.findall(".//w:p", ns))
            except Exception:
                raise HTTPException(status_code=422, detail=f"Le document {name} est illisible.")
            documents.append({"name": name, "text": text[:MAX_EXTRACTED_CHARS]})
    return images, documents
