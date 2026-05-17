"""Flask application factory for EPUB Reader/Editor."""
import json
import logging
import os
import shutil
import tempfile
import threading
import time

from flask import Flask, jsonify, request, render_template, send_file
from flask_socketio import SocketIO, emit, join_room, leave_room

from datetime import datetime

import config
from core import database
from core.catalog_parser import parse_catalog, detect_url_pattern
from core.chapter_fetcher import fetch_chapter
from core import utils

# ─── Logging ───────────────────────────────────────────────────────────

def setup_logging():
    log_format = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=log_format)

    log_file = os.path.join(config.DATA_DIR, "reader.log")
    try:
        from logging.handlers import RotatingFileHandler
        handler = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter(log_format))
        logging.getLogger().addHandler(handler)
    except Exception:
        pass


setup_logging()
logger = logging.getLogger(__name__)

# ─── App Factory ───────────────────────────────────────────────────────

socketio = SocketIO()


def create_app():
    app = Flask(__name__)
    app.secret_key = config.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_CONTENT_LENGTH

    # Init DB
    database.init_db()

    # Start backup loop
    _start_backup_loop()

    # Register routes
    _register_routes(app)

    # Init SocketIO
    socketio.init_app(app, cors_allowed_origins="*")

    return app


# ─── Backup Loop ───────────────────────────────────────────────────────

def _start_backup_loop():
    def loop():
        while True:
            time.sleep(config.BACKUP_INTERVAL)
            try:
                database.backup_db()
            except Exception:
                logger.exception("Backup failed")
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()


# ─── Routes ────────────────────────────────────────────────────────────

CONSENT_FILE = os.path.join(config.DATA_DIR, ".consent")


def _check_consent():
    return os.path.exists(CONSENT_FILE)


def _set_consent():
    os.makedirs(config.DATA_DIR, exist_ok=True)
    with open(CONSENT_FILE, "w") as f:
        f.write("1")


def _register_routes(app):

    # ── Main page ──────────────────────────────────────────────────

    @app.route("/")
    def index():
        return render_template("index.html")

    # ── Consent ────────────────────────────────────────────────────

    @app.route("/api/consent", methods=["GET"])
    def api_get_consent():
        return jsonify({"consented": _check_consent()})

    @app.route("/api/consent", methods=["POST"])
    def api_set_consent():
        _set_consent()
        return jsonify({"ok": True})

    # ── Project API ────────────────────────────────────────────────

    @app.route("/api/projects", methods=["GET"])
    def api_list_projects():
        status = request.args.get("status")
        projects = database.list_projects(status=status)
        return jsonify(projects)

    @app.route("/api/projects", methods=["POST"])
    def api_create_project():
        data = request.get_json() or {}
        title = data.get("title", "").strip()
        author = data.get("author", "").strip()
        pid = database.create_project(title=title, author=author)
        project = database.get_project(pid)
        return jsonify(project), 201

    @app.route("/api/projects/<int:pid>", methods=["GET"])
    def api_get_project(pid):
        project = database.get_project(pid)
        if not project:
            return jsonify({"error": "專案不存在"}), 404
        chapters = database.get_chapters_by_project(pid, include_body=False)
        project["chapters"] = chapters
        return jsonify(project)

    @app.route("/api/projects/<int:pid>", methods=["PUT"])
    def api_update_project(pid):
        data = request.get_json() or {}
        ok = database.update_project(pid, **data)
        if not ok:
            return jsonify({"error": "更新失敗或專案不存在"}), 404
        return jsonify(database.get_project(pid))

    @app.route("/api/projects/<int:pid>", methods=["DELETE"])
    def api_delete_project(pid):
        ok = database.delete_project(pid)
        if not ok:
            return jsonify({"error": "專案不存在"}), 404
        return jsonify({"ok": True})

    # ── Chapter API ────────────────────────────────────────────────

    @app.route("/api/projects/<int:pid>/chapters", methods=["GET"])
    def api_list_chapters(pid):
        chapters = database.get_chapters_by_project(pid, include_body=False)
        return jsonify(chapters)

    @app.route("/api/projects/<int:pid>/chapters/<int:cid>", methods=["GET"])
    def api_get_chapter(pid, cid):
        chapter = database.get_chapter(cid)
        if not chapter or chapter["project_id"] != pid:
            return jsonify({"error": "章節不存在"}), 404
        images = database.get_images_by_chapter(cid)
        chapter["images"] = images
        return jsonify(chapter)

    @app.route("/api/projects/<int:pid>/chapters", methods=["POST"])
    def api_create_chapter(pid):
        data = request.get_json() or {}
        title = data.get("title", "").strip() or "新章節"
        html_content = data.get("html", "")
        position = data.get("position")  # optional 0-based insert position
        chapters = database.get_chapters_by_project(pid)

        if position is not None:
            position = int(position)
            if position < 0:
                position = 0
            if position > len(chapters):
                position = len(chapters)
            # Shift existing chapters down to make room
            for ch in reversed(chapters[position:]):
                database.update_chapter(ch["id"], sort_order=ch["sort_order"] + 1)
            sort_order = position
        else:
            sort_order = len(chapters)

        cid = database.create_chapter(
            project_id=pid, title=title, sort_order=sort_order, source="manual",
        )
        if html_content:
            database.update_chapter(cid, edited_html=html_content, status="edited")
        chapter = database.get_chapter(cid)
        return jsonify(chapter), 201

    @app.route("/api/projects/<int:pid>/chapters/<int:cid>", methods=["PUT"])
    def api_update_chapter(pid, cid):
        data = request.get_json() or {}
        chapter = database.get_chapter(cid)
        if not chapter or chapter["project_id"] != pid:
            return jsonify({"error": "章節不存在"}), 404
        # Auto-set status to 'edited' when content changes
        if "edited_html" in data and data["edited_html"] != chapter.get("orig_html"):
            data["status"] = "edited"
        database.update_chapter(cid, **data)
        return jsonify(database.get_chapter(cid))

    @app.route("/api/projects/<int:pid>/chapters/<int:cid>", methods=["DELETE"])
    def api_delete_chapter(pid, cid):
        chapter = database.get_chapter(cid)
        if not chapter or chapter["project_id"] != pid:
            return jsonify({"error": "章節不存在"}), 404
        database.delete_images_by_chapter(cid)
        database.delete_chapter(cid)
        return jsonify({"ok": True})

    @app.route("/api/projects/<int:pid>/chapters/reorder", methods=["PUT"])
    def api_reorder_chapters(pid):
        data = request.get_json() or {}
        order = data.get("order", [])
        if not order:
            return jsonify({"error": "請提供 order 陣列"}), 400
        database.reorder_chapters(pid, order)
        return jsonify({"ok": True})

    @app.route("/api/projects/<int:pid>/chapters/batch-rename", methods=["PUT"])
    def api_batch_rename(pid):
        """Batch rename chapters with a pattern.

        JSON: { start: int, end: int, pattern: str }
        pattern uses {0001}-style format, e.g. "EP{0001}" → EP0001, EP0002...
        """
        data = request.get_json() or {}
        start = data.get("start")
        end = data.get("end")
        pattern = data.get("pattern", "").strip()
        if start is None or end is None or not pattern:
            return jsonify({"error": "請提供 start, end, pattern"}), 400
        chapters = database.get_chapters_by_project(pid)
        if start < 1 or end > len(chapters) or start > end:
            return jsonify({"error": "章節範圍無效"}), 400
        # Replace {0001} style with Python format
        fmt = pattern.replace("{", "{{").replace("}", "}}")
        # Find the first {digits} or {0digits} placeholder
        import re as _re
        m = _re.search(r"\{\{(\d+)\}\}", fmt)
        if not m:
            return jsonify({"error": "模式中需包含 {0001} 這類數字佔位符"}), 400
        raw = m.group(1)
        pad = len(raw)
        # Replace the escaped double braces back to single for the actual placeholder
        fmt = fmt.replace("{{" + raw + "}}", "{:0" + str(pad) + "d}")
        chapter_ids = []
        new_titles = []
        for i in range(start - 1, end):
            seq = i - (start - 1) + 1  # 1-based within range
            new_title = fmt.format(seq)
            chapter_ids.append(chapters[i]["id"])
            new_titles.append(new_title)
        database.batch_rename_chapters(pid, chapter_ids, new_titles)
        return jsonify({"ok": True, "renamed": len(chapter_ids)})


    # ── Catalog & Fetch API ─────────────────────────────────────────

    @app.route("/api/projects/<int:pid>/parse-catalog", methods=["POST"])
    def api_parse_catalog(pid):
        """Parse a catalog URL and return detected chapters."""
        data = request.get_json() or {}
        url = data.get("url", "").strip()
        if not url:
            return jsonify({"error": "請輸入目錄網址"}), 400

        try:
            chapters = parse_catalog(
                url,
                selector=data.get("selector") or None,
                url_pattern=data.get("url_pattern") or None,
                follow_chain=data.get("follow_chain", False),
            )
            detected = detect_url_pattern(chapters) if not data.get("url_pattern") else None
            return jsonify({
                "total": len(chapters),
                "chapters": chapters,
                "detected_pattern": detected,
            })
        except Exception as e:
            logger.exception("Catalog parse failed")
            return jsonify({"error": f"解析目錄失敗: {str(e)}"}), 400

    @app.route("/api/projects/<int:pid>/start-fetch", methods=["POST"])
    def api_start_fetch(pid):
        """Start fetching chapters in background with SocketIO progress."""
        data = request.get_json() or {}
        chapters_data = data.get("chapters", [])
        content_selector = data.get("content_selector") or None
        max_threads = int(data.get("max_threads", config.DEFAULT_MAX_THREADS))

        if not chapters_data:
            return jsonify({"error": "請提供章節列表"}), 400

        # Ensure project exists
        project = database.get_project(pid)
        if not project:
            return jsonify({"error": "專案不存在"}), 404

        # Insert chapters into DB
        chapter_ids = database.bulk_insert_chapters(pid, chapters_data)
        database.update_project(pid, status="importing")

        # Start background thread
        thread = threading.Thread(
            target=_run_fetch,
            args=(pid, chapters_data, chapter_ids, content_selector, max_threads),
            daemon=True,
        )
        thread.start()

        return jsonify({"ok": True, "total": len(chapters_data)})

    @app.route("/api/projects/<int:pid>/re-fetch/<int:cid>", methods=["POST"])
    def api_refetch_chapter(pid, cid):
        """Re-fetch a single chapter."""
        chapter = database.get_chapter(cid)
        if not chapter or chapter["project_id"] != pid:
            return jsonify({"error": "章節不存在"}), 404
        if not chapter.get("url"):
            return jsonify({"error": "該章節無 URL，無法重新抓取"}), 400

        thread = threading.Thread(
            target=_run_refetch,
            args=(pid, cid, chapter["url"], chapter.get("orig_title", "")),
            daemon=True,
        )
        thread.start()

        return jsonify({"ok": True})

    # ── EPUB Import API ────────────────────────────────────────────

    @app.route("/api/import/epub", methods=["POST"])
    def api_import_epub():
        """Upload and import an existing EPUB file."""
        if "file" not in request.files:
            return jsonify({"error": "請選擇 EPUB 檔案"}), 400

        file = request.files["file"]
        if not file.filename.lower().endswith(".epub"):
            return jsonify({"error": "請上傳 .epub 檔案"}), 400

        # Save to temp location
        tmp_dir = tempfile.mkdtemp()
        tmp_path = os.path.join(tmp_dir, "import.epub")
        try:
            file.save(tmp_path)

            # Parse EPUB
            from core.epub_reader import read_epub
            epub_data = read_epub(tmp_path)

            title = request.form.get("title", "").strip() or epub_data["title"]
            author = request.form.get("author", "").strip() or epub_data["author"]

            # Create project
            pid = database.create_project(title=title, author=author)
            project_dir = os.path.join(config.PROJECTS_DIR, str(pid))
            os.makedirs(project_dir, exist_ok=True)

            # Save cover
            if epub_data.get("cover_data"):
                cover_ext = ".jpg"
                if epub_data.get("cover_media_type") == "image/png":
                    cover_ext = ".png"
                cover_path = os.path.join(project_dir, f"cover{cover_ext}")
                with open(cover_path, "wb") as f:
                    f.write(epub_data["cover_data"])
                database.update_project(pid, cover_path=cover_path)

            # Insert chapters
            for ch in epub_data["chapters"]:
                database.create_chapter(
                    project_id=pid,
                    title=ch["title"],
                    sort_order=ch["sort_order"],
                    source="imported",
                )
                # Get the latest chapter to set its HTML
                chapters = database.get_chapters_by_project(pid, include_body=True)
                if chapters:
                    latest = chapters[-1]
                    database.update_chapter(
                        latest["id"],
                        orig_html=ch["body_html"],
                        edited_html=ch["body_html"],
                        status="success",
                    )

            database.update_project(pid, status="editing")

            return jsonify({
                "project_id": pid,
                "title": title,
                "author": author,
                "chapter_count": len(epub_data["chapters"]),
            }), 201

        except Exception as e:
            logger.exception("EPUB import failed")
            return jsonify({"error": f"匯入失敗: {str(e)}"}), 400
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    @app.route("/api/projects/<int:pid>/detect-missing", methods=["POST"])
    def api_detect_missing(pid):
        """Detect missing chapters by comparing existing with catalog."""
        data = request.get_json() or {}
        url = data.get("url", "").strip()
        if not url:
            return jsonify({"error": "請輸入目錄網址"}), 400

        try:
            from core.epub_reader import find_missing_chapters

            existing = database.get_chapters_by_project(pid, include_body=False)
            catalog = parse_catalog(
                url,
                selector=data.get("selector") or None,
                url_pattern=data.get("url_pattern") or None,
                follow_chain=data.get("follow_chain", False),
            )

            missing = find_missing_chapters(existing, catalog)

            existing_titles = [ch.get("edited_title") or ch.get("orig_title") or "" for ch in existing]

            return jsonify({
                "existing_titles": existing_titles,
                "missing": missing,
                "total_missing": len(missing),
            })
        except Exception as e:
            logger.exception("Detect missing failed")
            return jsonify({"error": f"偵測失敗: {str(e)}"}), 400

    @app.route("/api/projects/<int:pid>/continue-fetch", methods=["POST"])
    def api_continue_fetch(pid):
        """Fetch missing chapters and append to existing project."""
        data = request.get_json() or {}
        chapters_data = data.get("chapters", [])
        if not chapters_data:
            return jsonify({"error": "請提供章節列表"}), 400

        # Get max sort_order
        existing = database.get_chapters_by_project(pid, include_body=False)
        max_order = max((ch.get("sort_order", 0) for ch in existing), default=-1) + 1

        # Add sort_order to chapters
        for i, ch in enumerate(chapters_data):
            ch["sort_order_offset"] = max_order + i

        chapter_ids = []
        for ch in chapters_data:
            cid = database.create_chapter(
                project_id=pid,
                title=ch["title"],
                url=ch["url"],
                sort_order=ch["sort_order_offset"],
                source="fetched",
            )
            chapter_ids.append(cid)

        database.update_project(pid, status="importing")

        thread = threading.Thread(
            target=_run_fetch,
            args=(pid, chapters_data, chapter_ids, data.get("content_selector"), config.DEFAULT_MAX_THREADS),
            daemon=True,
        )
        thread.start()

        return jsonify({"ok": True, "total": len(chapters_data)})

    # ── Export API ─────────────────────────────────────────────────

    @app.route("/api/projects/<int:pid>/export", methods=["GET"])
    def api_export_epub(pid):
        """Export project as EPUB file."""
        project = database.get_project(pid)
        if not project:
            return jsonify({"error": "專案不存在"}), 404

        from core.epub_builder import build_epub

        chapters = database.get_chapters_by_project(pid, include_body=True)
        if not chapters:
            return jsonify({"error": "無章節可匯出"}), 400

        # Attach images to each chapter
        for ch in chapters:
            ch["images"] = database.get_images_by_chapter(ch["id"])

        # Build EPUB to downloads directory
        output_dir = config.DOWNLOADS_DIR
        os.makedirs(output_dir, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_title = utils.safe_filename(project["title"] or "book")
        safe_author = utils.safe_filename(project["author"] or "unknown")
        epub_filename = f"{safe_title}_{safe_author}_{timestamp}.epub"
        epub_path = os.path.join(output_dir, epub_filename)

        cover_path = project.get("cover_path") or None
        if cover_path and not os.path.exists(cover_path):
            cover_path = None

        build_epub(
            title=project["title"] or "Untitled",
            author=project["author"] or "Unknown",
            chapters=chapters,
            output_path=epub_path,
            cover_path=cover_path,
        )

        database.update_project(pid, status="completed")

        response = send_file(
            epub_path,
            mimetype="application/epub+zip",
            as_attachment=True,
            download_name=epub_filename,
        )
        from urllib.parse import quote
        response.headers["X-Save-Path"] = quote(os.path.abspath(epub_path), safe="/:.")
        return response


# ─── Background Fetch ─────────────────────────────────────────────────


def _run_fetch(pid, chapters_data, chapter_ids, content_selector, max_threads):
    """Background task: fetch chapters with ThreadPoolExecutor and push progress."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    project_dir = os.path.join(config.PROJECTS_DIR, str(pid))
    os.makedirs(project_dir, exist_ok=True)

    total = len(chapters_data)
    completed = 0
    failed = 0

    def fetch_one(ch_data, ch_id):
        try:
            result = fetch_chapter(
                ch_data["url"],
                selector=content_selector,
                fallback_title=ch_data["title"],
                image_dir=project_dir,
            )
            # Update DB
            db_updates = {
                "orig_title": result["title"],
                "edited_title": result["title"],
                "orig_html": result["raw_html"],
                "edited_html": result["body_html"],
                "status": "success",
            }
            database.update_chapter(ch_id, **db_updates)

            # Save images
            for img in result.get("images", []):
                database.create_image(
                    chapter_id=ch_id,
                    local_path=img["local_path"],
                    original_url=img["original_url"],
                    file_name=img["file_name"],
                    media_type=img["media_type"],
                )
            return True, ch_data["title"]
        except Exception as e:
            logger.warning("Failed to fetch '%s': %s", ch_data["title"], e)
            database.update_chapter(ch_id, status="failed", orig_html="", edited_html=f"<p>抓取失敗: {e}</p>")
            return False, ch_data["title"]

    with ThreadPoolExecutor(max_workers=max_threads) as executor:
        futures = {
            executor.submit(fetch_one, ch_data, ch_ids): (ch_data, ch_ids)
            for ch_data, ch_ids in zip(chapters_data, chapter_ids)
        }
        for future in as_completed(futures):
            ok, title = future.result()
            if ok:
                completed += 1
            else:
                failed += 1

            socketio.emit("fetch_progress", {
                "project_id": pid,
                "total": total,
                "completed": completed,
                "failed": failed,
                "current_title": title,
                "current_url": chapters_data[completed + failed - 1]["url"] if completed + failed <= total else "",
            }, room=f"project_{pid}")

    # Mark project status
    new_status = "editing"
    database.update_project(pid, status=new_status)

    # Get failed list
    failed_chapters = [
        database.get_chapter(cid) for cid in chapter_ids
    ]
    failed_list = [
        ch["edited_title"] or ch["orig_title"]
        for ch in failed_chapters if ch and ch["status"] == "failed"
    ]

    socketio.emit("fetch_complete", {
        "project_id": pid,
        "total": total,
        "completed": completed,
        "failed": failed,
        "failed_list": failed_list,
    }, room=f"project_{pid}")


def _run_refetch(pid, cid, url, title):
    """Re-fetch a single chapter."""
    project_dir = os.path.join(config.PROJECTS_DIR, str(pid))
    os.makedirs(project_dir, exist_ok=True)

    try:
        result = fetch_chapter(url, fallback_title=title, image_dir=project_dir)
        database.update_chapter(cid,
            orig_title=result["title"],
            edited_title=result["title"],
            orig_html=result["raw_html"],
            edited_html=result["body_html"],
            status="success",
        )
        # Replace images
        database.delete_images_by_chapter(cid)
        for img in result.get("images", []):
            database.create_image(
                chapter_id=cid,
                local_path=img["local_path"],
                original_url=img["original_url"],
                file_name=img["file_name"],
                media_type=img["media_type"],
            )
        socketio.emit("chapter_fetched", {
            "project_id": pid,
            "chapter_id": cid,
            "title": result["title"],
        }, room=f"project_{pid}")
    except Exception as e:
        logger.warning("Re-fetch failed for %s: %s", url, e)
        database.update_chapter(cid, status="failed")
        socketio.emit("fetch_error", {
            "project_id": pid,
            "chapter_title": title,
            "error": str(e),
        }, room=f"project_{pid}")


# ─── SocketIO Events ──────────────────────────────────────────────────

@socketio.on("join_project")
def handle_join_project(data):
    pid = data.get("project_id")
    if pid:
        room = f"project_{pid}"
        join_room(room)
        emit("joined", {"project_id": pid, "room": room})


@socketio.on("leave_project")
def handle_leave_project(data):
    pid = data.get("project_id")
    if pid:
        leave_room(f"project_{pid}")


# ─── Main ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = create_app()
    logger.info("Starting EPUB Reader on http://127.0.0.1:5000")
    socketio.run(app, host="127.0.0.1", port=5000, debug=True)
