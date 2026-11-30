"""Bounded read-only current.json consumer for tfg.safeflight-exchange/1.

Reference: TFG safeflight-mission-v1.md section 8. The digest detects corruption,
not the writer's identity. This module never opens a vehicle or sends commands.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat

from .SupervisorMission import validate_mission

SCHEMA = 'tfg.safeflight-exchange/1'
MAX_BYTES = 4 * 1024 * 1024
KEYS = {'schema', 'content_sha256', 'content', 'live_telemetry', 'authority'}


class ExchangeRejected(ValueError):
    pass


def parse_exchange(data, *, now=None):
    if len(data) > MAX_BYTES:
        raise ExchangeRejected('FILE_TOO_LARGE')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ExchangeRejected('JSON_FIELD_REPEATED: '+key)
            result[key] = value
        return result
    def constant(_):
        raise ValueError('non-finite JSON')
    try:
        document = json.loads(data.decode('utf-8'), object_pairs_hook=unique, parse_constant=constant)
    except ExchangeRejected:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ExchangeRejected('NOT_COMPLETE_JSON') from None
    if not isinstance(document, dict):
        raise ExchangeRejected('NOT_A_DOCUMENT')
    ex = document.get('exchange')
    if not isinstance(ex, dict) or ex.get('schema') != SCHEMA:
        raise ExchangeRejected('EXCHANGE_SCHEMA_NOT_SUPPORTED')
    if set(ex) != KEYS:
        raise ExchangeRejected('EXCHANGE_FIELDS')
    if ex['live_telemetry'] is not False or ex['authority'] != 'NONE':
        raise ExchangeRejected('EXCHANGE_CLAIMS_LIVE_DATA_OR_AUTHORITY')
    try:
        canonical = json.dumps({k:v for k,v in document.items() if k != 'exchange'},
            sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (ValueError, UnicodeError, RecursionError):
        raise ExchangeRejected('NOT_COMPLETE_JSON') from None
    if hashlib.sha256(canonical).hexdigest() != ex['content_sha256']:
        raise ExchangeRejected('CONTENT_HASH_MISMATCH')
    try:
        validate_mission(document, now)
    except ValueError as exc:
        raise ExchangeRejected('SNAPSHOT_REJECTED: '+str(exc)) from None
    verification = document['mission']['run_verification']
    expected = ('PLANNING_STATE' if verification is None else
        'HISTORICAL_RECORD' if verification['status'] == 'VERIFIED' else 'HISTORICAL_RECORD_NOT_VERIFIED')
    if ex['content'] != expected:
        raise ExchangeRejected('CONTENT_LABEL')
    return document


@dataclass(frozen=True)
class ExchangeRead:
    document: dict | None
    sha256: str
    access_note: str


class ExchangeReader:
    """One open/read/close per poll. Unchanged bytes are not a new snapshot.

    Call in an I/O worker. The GUI then passes a new document to the existing
    adapter, whose monotonic timestamp and identity checks remain authoritative.
    Only current.json is opened; no directory scan, temporaries or sidecar paths.
    """
    def __init__(self, directory):
        if not directory or not Path(directory).is_absolute():
            raise ExchangeRejected('EXCHANGE_DIR_EXPLICIT_ABSOLUTE_REQUIRED')
        self.directory = Path(directory)
        self.last_digest = None

    def read(self):
        ds = self.directory.stat()
        if not stat.S_ISDIR(ds.st_mode):
            raise ExchangeRejected('EXCHANGE_DIR_MISSING')
        windows_access = os.name == 'nt'
        if not windows_access and ds.st_mode & 0o022:
            raise ExchangeRejected('EXCHANGE_DIR_WRITABLE_BY_OTHER_ACCOUNTS')
        note = ('ACL de Windows: revisar quién puede sustituir current.json' if windows_access else
                'Directorio POSIX sin escritura de grupo/otros; identidad del escritor no autenticada')
        path = self.directory/'current.json'
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, 'st_file_attributes', 0) & 0x400:
            raise ExchangeRejected('CURRENT_LINK_OR_REPARSE_POINT')
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, 'rb') as source:
            current = os.fstat(source.fileno())
            if not stat.S_ISREG(current.st_mode):
                raise ExchangeRejected('CURRENT_NOT_REGULAR_FILE')
            if current.st_size > MAX_BYTES:
                raise ExchangeRejected('FILE_TOO_LARGE')
            data = source.read(MAX_BYTES+1)
        digest = hashlib.sha256(data).hexdigest()
        if digest == self.last_digest:
            return ExchangeRead(None, digest, note)
        document = parse_exchange(data)
        # Invalid candidates are retried and remain errors. Adapter rejections
        # also stay visible; a duplicate never becomes another accepted update.
        self.last_digest = digest
        return ExchangeRead(document, digest, note)
