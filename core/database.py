"""SQLite database layer for the EPUB reader/editor."""
import logging
import os
import sqlite3
import shutil
from datetime import datetime

import config

logger = logging.getLogger(__name__)


def get_db():
    """Get a SQLite connection with row factory and WAL mode."""
    os.makedirs(config.DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Create tables if they don't exist."""
    conn = get_db()
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS project (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                title           TEXT NOT NULL DEFAULT '',
                author          TEXT NOT NULL DEFAULT '',
                cover_path      TEXT NOT NULL DEFAULT '',
                status          TEXT NOT NULL DEFAULT 'draft'
                                CHECK(status IN ('draft','importing','editing','completed')),
                created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS chapter (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id      INTEGER NOT NULL,
                orig_title      TEXT NOT NULL DEFAULT '',
                edited_title    TEXT NOT NULL DEFAULT '',
                orig_html       TEXT NOT NULL DEFAULT '',
                edited_html     TEXT NOT NULL DEFAULT '',
                sort_order      INTEGER NOT NULL DEFAULT 0,
                url             TEXT NOT NULL DEFAULT '',
                status          TEXT NOT NULL DEFAULT 'pending'
                                CHECK(status IN ('pending','success','failed','edited')),
                source          TEXT NOT NULL DEFAULT 'fetched'
                                CHECK(source IN ('fetched','imported','manual')),
                created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (project_id) REFERENCES project(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS image (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                chapter_id      INTEGER NOT NULL,
                local_path      TEXT NOT NULL DEFAULT '',
                original_url    TEXT NOT NULL DEFAULT '',
                file_name       TEXT NOT NULL DEFAULT '',
                media_type      TEXT NOT NULL DEFAULT 'image/jpeg',
                created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (chapter_id) REFERENCES chapter(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chapter_project ON chapter(project_id, sort_order);
            CREATE INDEX IF NOT EXISTS idx_image_chapter ON image(chapter_id);
        """)
        conn.commit()
    finally:
        conn.close()


# ─── Backup ────────────────────────────────────────────────────────────

def backup_db():
    """Copy current DB to backups dir, keep last MAX_BACKUPS copies."""
    os.makedirs(config.BACKUP_DIR, exist_ok=True)
    if not os.path.exists(config.DB_PATH):
        return None

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(config.BACKUP_DIR, f"reader_{timestamp}.db")
    shutil.copy2(config.DB_PATH, backup_path)

    # Prune old backups
    backups = sorted(
        [f for f in os.listdir(config.BACKUP_DIR) if f.startswith("reader_")],
        reverse=True,
    )
    for old in backups[config.MAX_BACKUPS:]:
        try:
            os.remove(os.path.join(config.BACKUP_DIR, old))
        except OSError:
            pass

    return backup_path


# ─── Project CRUD ──────────────────────────────────────────────────────

def create_project(title="", author=""):
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO project (title, author) VALUES (?, ?)",
            (title, author),
        )
        pid = cur.lastrowid
        conn.commit()
        return pid
    finally:
        conn.close()


def get_project(pid):
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT * FROM project WHERE id = ?", (pid,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_projects(status=None):
    conn = get_db()
    try:
        if status:
            rows = conn.execute(
                "SELECT p.*, (SELECT COUNT(*) FROM chapter WHERE project_id = p.id) AS chapter_count "
                "FROM project p WHERE p.status = ? ORDER BY p.updated_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT p.*, (SELECT COUNT(*) FROM chapter WHERE project_id = p.id) AS chapter_count "
                "FROM project p ORDER BY p.updated_at DESC",
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def update_project(pid, **kwargs):
    allowed = {"title", "author", "cover_path", "status"}
    updates = {k: v for k, v in kwargs.items() if k in allowed}
    if not updates:
        return False
    updates["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [pid]
    conn = get_db()
    try:
        conn.execute(f"UPDATE project SET {set_clause} WHERE id = ?", values)
        conn.commit()
        return True
    finally:
        conn.close()


def delete_project(pid):
    """Delete project and its project directory on disk."""
    project = get_project(pid)
    if not project:
        return False

    conn = get_db()
    try:
        conn.execute("DELETE FROM project WHERE id = ?", (pid,))
        conn.commit()
    finally:
        conn.close()

    # Remove project data directory
    proj_dir = os.path.join(config.PROJECTS_DIR, str(pid))
    if os.path.isdir(proj_dir):
        shutil.rmtree(proj_dir, ignore_errors=True)
    return True


# ─── Chapter CRUD ──────────────────────────────────────────────────────

def create_chapter(project_id, title="", url="", sort_order=0, source="fetched"):
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO chapter (project_id, orig_title, edited_title, url, sort_order, source) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, title, title, url, sort_order, source),
        )
        cid = cur.lastrowid
        conn.commit()
        return cid
    finally:
        conn.close()


def bulk_insert_chapters(project_id, chapters):
    """Insert multiple chapters at once. chapters: list of {title, url}"""
    conn = get_db()
    try:
        ids = []
        for i, ch in enumerate(chapters):
            cur = conn.execute(
                "INSERT INTO chapter (project_id, orig_title, edited_title, url, sort_order, source) "
                "VALUES (?, ?, ?, ?, ?, 'fetched')",
                (project_id, ch["title"], ch["title"], ch["url"], i),
            )
            ids.append(cur.lastrowid)
        conn.commit()
        return ids
    finally:
        conn.close()


def get_chapter(cid):
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM chapter WHERE id = ?", (cid,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_chapters_by_project(pid, include_body=False):
    conn = get_db()
    try:
        if include_body:
            rows = conn.execute(
                "SELECT * FROM chapter WHERE project_id = ? ORDER BY sort_order",
                (pid,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, project_id, orig_title, edited_title, sort_order, url, status, source, created_at, updated_at "
                "FROM chapter WHERE project_id = ? ORDER BY sort_order",
                (pid,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def update_chapter(cid, **kwargs):
    allowed = {"orig_title", "edited_title", "orig_html", "edited_html",
               "sort_order", "url", "status"}
    updates = {k: v for k, v in kwargs.items() if k in allowed}
    if not updates:
        return False
    updates["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [cid]
    conn = get_db()
    try:
        conn.execute(f"UPDATE chapter SET {set_clause} WHERE id = ?", values)
        conn.commit()
        return True
    finally:
        conn.close()


def delete_chapter(cid):
    conn = get_db()
    try:
        conn.execute("DELETE FROM chapter WHERE id = ?", (cid,))
        conn.commit()
        return True
    finally:
        conn.close()


def reorder_chapters(pid, ordered_ids):
    """Batch-update sort_order to match the given list of chapter IDs."""
    conn = get_db()
    try:
        for i, cid in enumerate(ordered_ids):
            conn.execute(
                "UPDATE chapter SET sort_order = ?, updated_at = datetime('now','localtime') "
                "WHERE id = ? AND project_id = ?",
                (i, cid, pid),
            )
        conn.commit()
        return True
    finally:
        conn.close()


def batch_rename_chapters(pid, chapter_ids, new_titles):
    """Rename multiple chapters at once.

    Args:
        pid: project ID
        chapter_ids: list of chapter IDs
        new_titles: list of new edited_title values (same length as chapter_ids)
    """
    conn = get_db()
    try:
        for cid, title in zip(chapter_ids, new_titles):
            conn.execute(
                "UPDATE chapter SET edited_title = ?, updated_at = datetime('now','localtime') "
                "WHERE id = ? AND project_id = ?",
                (title, cid, pid),
            )
        conn.commit()
        return True
    finally:
        conn.close()


# ─── Image CRUD ────────────────────────────────────────────────────────

def create_image(chapter_id, local_path, original_url, file_name, media_type="image/jpeg"):
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO image (chapter_id, local_path, original_url, file_name, media_type) "
            "VALUES (?, ?, ?, ?, ?)",
            (chapter_id, local_path, original_url, file_name, media_type),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_images_by_chapter(cid):
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM image WHERE chapter_id = ?", (cid,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_images_by_project(pid):
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT i.* FROM image i JOIN chapter c ON i.chapter_id = c.id "
            "WHERE c.project_id = ? ORDER BY i.id", (pid,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def delete_images_by_chapter(cid):
    conn = get_db()
    try:
        conn.execute("DELETE FROM image WHERE chapter_id = ?", (cid,))
        conn.commit()
    finally:
        conn.close()
