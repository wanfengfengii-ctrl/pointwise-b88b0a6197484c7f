import json
from sqlite3 import Connection

from lecture.storage import ServiceError, require_number


def read_archive(db: Connection, archive_id: int) -> dict:
    require_number(archive_id, 'archive_id')
    row = db.execute('SELECT payload_json FROM archives WHERE archive_id = ?', (archive_id,)).fetchone()
    if row is None:
        raise ServiceError('unknown_archive', 'Archive number does not exist', 404)
    return {'archive_id': archive_id, **json.loads(row['payload_json'])}
