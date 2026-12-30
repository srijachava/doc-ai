import json
import sqlite3
from pathlib import Path

import chromadb


class Store:
    def __init__(self, settings):
        path = Path(settings.data_dir)
        path.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path / "ledger.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, source TEXT, strategy TEXT,
              raw BLOB, normalized TEXT, duplicates INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS chunks(id TEXT PRIMARY KEY, document_id TEXT,
              text TEXT, metadata TEXT, embedding TEXT);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        """)
        identity = json.dumps(
            {"model": settings.embedding_model, "prefix": "nomic-v1"}, sort_keys=True
        )
        previous = self.db.execute(
            "SELECT value FROM settings WHERE key='embedding'"
        ).fetchone()
        if previous and previous[0] != identity:
            raise ValueError(
                "Embedding model changed; use a fresh project data directory"
            )
        self.db.execute(
            "INSERT OR IGNORE INTO settings VALUES('embedding', ?)", (identity,)
        )
        self.db.commit()
        self.client = (
            chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
            if settings.chroma_host
            else chromadb.PersistentClient(path=str(path / "chroma"))
        )
        self.collection = self.client.get_or_create_collection(
            "docintel_chunks", metadata={"hnsw:space": "cosine"}
        )
        self.reconcile()

    def chunks(self):
        return [
            {
                "id": row["id"],
                "document_id": row["document_id"],
                "text": row["text"],
                "metadata": json.loads(row["metadata"]),
                "embedding": json.loads(row["embedding"]),
            }
            for row in self.db.execute("SELECT * FROM chunks ORDER BY id")
        ]

    def upsert(self, rows):
        for start in range(0, len(rows), 128):
            batch = rows[start : start + 128]
            self.collection.upsert(
                ids=[r["id"] for r in batch],
                documents=[r["text"] for r in batch],
                metadatas=[r["metadata"] for r in batch],
                embeddings=[r["embedding"] for r in batch],
            )

    def reconcile(self):
        rows = self.chunks()
        unwanted = set(self.collection.get(include=[])["ids"]) - {r["id"] for r in rows}
        if unwanted:
            self.collection.delete(ids=list(unwanted))
        self.upsert(rows)

    def documents(self):
        return [
            dict(row)
            for row in self.db.execute("""SELECT d.id, d.source, d.strategy, d.duplicates,
            d.created, count(c.id) AS chunks FROM documents d LEFT JOIN chunks c ON c.document_id=d.id
            GROUP BY d.id ORDER BY d.created DESC""")
        ]
