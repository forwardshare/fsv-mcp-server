"""
Ingest FSV Drive docs → chunk → embed → persist to SKLearnVectorStore parquet.

Same pattern as the fsv-mcp-demo, with one swap: credentials come from the
per-user OAuth flow in `oauth.py` (refresh token in OS keychain), NOT a service
account JSON.

Run once after `python -m app.mcp_servers.fsv_docs.oauth`:

    python -m app.mcp_servers.fsv_docs.ingest
"""

from __future__ import annotations

import io
import logging

from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from langchain_community.vectorstores import SKLearnVectorStore
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader

from app.config import get_settings
from app.mcp_servers.fsv_docs.oauth import get_user_credentials
from app.mcp_servers.fsv_docs.observability import configure_stderr_logging

log = logging.getLogger(__name__)

SUPPORTED_MIMES = {"application/vnd.google-apps.document", "application/pdf"}


def _drive_service(creds):
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _list_supported_files(svc, folder_id: str) -> list[dict]:
    """Walk the folder recursively; return file dicts (id, name, mimeType)."""
    found: list[dict] = []
    stack = [folder_id]
    while stack:
        parent = stack.pop()
        page_token = None
        while True:
            resp = (
                svc.files()
                .list(
                    q=f"'{parent}' in parents and trashed=false",
                    fields="nextPageToken, files(id,name,mimeType)",
                    pageSize=1000,
                    pageToken=page_token,
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                )
                .execute()
            )
            for f in resp.get("files", []):
                if f["mimeType"] == "application/vnd.google-apps.folder":
                    stack.append(f["id"])
                elif f["mimeType"] in SUPPORTED_MIMES:
                    found.append(f)
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
    return found


def _download_bytes(svc, request) -> bytes:
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue()


def _file_to_text(svc, f: dict) -> str:
    if f["mimeType"] == "application/vnd.google-apps.document":
        data = _download_bytes(
            svc, svc.files().export_media(fileId=f["id"], mimeType="text/plain")
        )
        return data.decode("utf-8", errors="replace")
    data = _download_bytes(
        svc, svc.files().get_media(fileId=f["id"], supportsAllDrives=True)
    )
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def load_fsv_docs() -> list[Document]:
    """Load all Google Docs and PDFs from the FSV Drive folder using user OAuth."""
    settings = get_settings()
    log.info("Loading FSV docs from Google Drive (user OAuth)...")
    creds = get_user_credentials(settings.GOOGLE_CLIENT_SECRETS_PATH)
    svc = _drive_service(creds)

    files = _list_supported_files(svc, settings.FSV_DRIVE_FOLDER_ID)
    log.info(f"Found {len(files)} supported files in folder")
    if not files:
        raise RuntimeError(
            "No supported files found. Check folder sharing and folder ID."
        )

    docs: list[Document] = []
    for f in files:
        text = _file_to_text(svc, f)
        if not text.strip():
            log.info(f"  (skipping empty) {f['name']}")
            continue
        docs.append(
            Document(
                page_content=text,
                metadata={
                    "title": f["name"],
                    "source": f["id"],
                    "mimeType": f["mimeType"],
                },
            )
        )
    if not docs:
        raise RuntimeError(
            "No Google Docs or PDFs were loaded. Check folder sharing, folder ID, "
            "and file MIME types."
        )
    log.info(f"Loaded {len(docs)} documents")
    for doc in docs:
        log.info(
            f"  - {doc.metadata.get('title', 'untitled')} ({doc.metadata.get('source', '')})"
        )
    return docs


def build_vectorstore(docs: list[Document]) -> SKLearnVectorStore:
    """Chunk, embed, and persist to a SKLearnVectorStore parquet."""
    settings = get_settings()
    log.info("Splitting documents...")
    splitter = RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        chunk_size=settings.FSV_CHUNK_SIZE,
        chunk_overlap=settings.FSV_CHUNK_OVERLAP,
    )
    splits = splitter.split_documents(docs)
    log.info(f"Created {len(splits)} chunks")

    log.info("Embedding and persisting vector store...")
    embeddings = OpenAIEmbeddings(
        model=settings.EMBEDDING_MODEL,
        api_key=settings.OPENAI_API_KEY,
    )
    vectorstore = SKLearnVectorStore.from_documents(
        documents=splits,
        embedding=embeddings,
        persist_path=settings.FSV_VECTORSTORE_PATH,
        serializer="parquet",
    )
    vectorstore.persist()
    log.info(f"Vector store saved to {settings.FSV_VECTORSTORE_PATH}")
    return vectorstore


if __name__ == "__main__":
    configure_stderr_logging("INFO")
    docs = load_fsv_docs()
    build_vectorstore(docs)
