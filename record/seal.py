from dataclasses import asdict, dataclass
import json
from sqlite3 import Connection

from record.assemble import ArchivePayload


@dataclass(frozen=True)
class SealedArchive:
    archive_id: int
    payload: ArchivePayload


def initialize_archives(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS archives (
            archive_id INTEGER PRIMARY KEY,
            lecture_id TEXT NOT NULL UNIQUE REFERENCES lectures(lecture_id),
            payload_json TEXT NOT NULL
        )
    ''')


def seal_archive(db: Connection, payload: ArchivePayload) -> SealedArchive:
    cursor = db.execute(
        'INSERT INTO archives(lecture_id, payload_json) VALUES (?, ?)',
        (payload.lecture_id, json.dumps(asdict(payload), ensure_ascii=False)),
    )
    return SealedArchive(cursor.lastrowid, payload)
