"""Opt-in local exact-request cache. Stores validated AI responses, not API keys.
Delete the local database to clear it; it may contain private client text.
"""
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]

def cache_enabled():
    return os.getenv('BRIEFREADY_LLM_CACHE', 'false').lower() in ('true', '1', 'yes')

def cache_key(prompt, schema, configuration):
    raw = json.dumps(['v0.5-cache-1', prompt, schema.model_json_schema(), configuration], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()

def _connect():
    path = Path(os.getenv('BRIEFREADY_LLM_CACHE_PATH') or ROOT / 'data' / 'llm_cache.sqlite3')
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=3)
    con.execute('CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, payload TEXT NOT NULL, created REAL NOT NULL)')
    return con

def read(key, schema):
    try:
        from contextlib import closing
        with closing(_connect()) as con:
            row = con.execute('SELECT payload, created FROM responses WHERE key=?', (key,)).fetchone()
        if row and time.time() - row[1] < 86400:
            return schema.model_validate_json(row[0])
    except (OSError, sqlite3.Error, ValueError):
        pass
    return None

def write(key, result: BaseModel):
    try:
        from contextlib import closing
        with closing(_connect()) as con, con:
            con.execute('DELETE FROM responses WHERE created < ?', (time.time() - 86400,))
            con.execute('INSERT OR REPLACE INTO responses VALUES (?,?,?)', (key, result.model_dump_json(), time.time()))
            con.execute('DELETE FROM responses WHERE key IN (SELECT key FROM responses ORDER BY created DESC LIMIT -1 OFFSET 500)')
    except (OSError, sqlite3.Error, ValueError):
        pass
