import json
import threading
import time
from datetime import datetime, timezone

from sqlalchemy import text

from app.core.database import SessionLocal

MAX_RECORDING = 2 * 1024 * 1024
FLUSH_BATCH = 40


class SessionCastRecorder:
    """Asciinema v2 格式会话录像（支持视频式回放）。"""

    def __init__(self, record_id: int, *, width: int = 120, height: int = 40, title: str = "") -> None:
        self.record_id = record_id
        self.width = width
        self.height = height
        self.title = title
        self._started = time.monotonic()
        self._pending: list[str] = []
        self._header_written = False
        self._stored_bytes = 0
        self._bytes_loaded = False
        self._lock = threading.Lock()
        self.flush_header()

    def _elapsed(self) -> float:
        return round(time.monotonic() - self._started, 4)

    def _ensure_header(self) -> str:
        header = {
            "version": 2,
            "width": self.width,
            "height": self.height,
            "timestamp": int(datetime.now(timezone.utc).timestamp()),
            "title": self.title,
        }
        return json.dumps(header, ensure_ascii=False)

    def flush_header(self) -> None:
        if self._header_written:
            return
        self._pending.append(self._ensure_header())
        self._header_written = True
        self.flush(sync=True)

    def record_output(self, data: str) -> None:
        if data:
            self._append("o", data)

    def record_input(self, data: str) -> None:
        if data:
            self._append("i", data)

    def record_resize(self, cols: int, rows: int) -> None:
        self.width = cols
        self.height = rows
        self._append("r", f"{cols}x{rows}")

    def _append(self, event_type: str, data: str) -> None:
        if not self._header_written:
            self._pending.append(self._ensure_header())
            self._header_written = True
        line = json.dumps([self._elapsed(), event_type, data], ensure_ascii=False)
        with self._lock:
            self._pending.append(line)
            should_flush = len(self._pending) >= FLUSH_BATCH
        if should_flush:
            self.flush()

    def _write_chunk(self, chunk: str) -> None:
        if not chunk:
            return
        db = SessionLocal()
        try:
            if not self._bytes_loaded:
                row = db.execute(
                    text(
                        "SELECT COALESCE(LENGTH(transcript), 0) FROM terminal_session_records "
                        "WHERE id = :id AND status = 'active'"
                    ),
                    {"id": self.record_id},
                ).scalar()
                if row is None:
                    return
                self._stored_bytes = int(row)
                self._bytes_loaded = True
            if self._stored_bytes >= MAX_RECORDING:
                return
            allowed = MAX_RECORDING - self._stored_bytes
            to_write = chunk[:allowed]
            if not to_write:
                return
            updated = db.execute(
                text(
                    "UPDATE terminal_session_records "
                    "SET transcript = COALESCE(transcript, '') || :chunk, recording_format = 'asciicast' "
                    "WHERE id = :id AND status = 'active'"
                ),
                {"chunk": to_write, "id": self.record_id},
            )
            if updated.rowcount:
                db.commit()
                self._stored_bytes += len(to_write)
        finally:
            db.close()

    def flush(self, *, sync: bool = False) -> None:
        with self._lock:
            if not self._pending:
                return
            lines = self._pending
            self._pending = []
        chunk = "\n".join(lines) + "\n"

        if sync:
            self._write_chunk(chunk)
            return

        threading.Thread(target=self._write_chunk, args=(chunk,), daemon=True).start()


def normalize_asciicast(transcript: str | None) -> str:
    """将错误格式的 v3 录像转为播放器可识别的 v2 格式。"""
    if not transcript:
        return ""
    lines = transcript.split("\n")
    first = lines[0].strip()
    if not first.startswith("{"):
        return transcript
    try:
        header = json.loads(first)
    except json.JSONDecodeError:
        return transcript

    version = header.get("version")
    if version == 3 and "term" not in header and ("width" in header or "height" in header):
        new_header = {
            "version": 2,
            "width": header.get("width", 120),
            "height": header.get("height", 40),
            "timestamp": header.get("timestamp", 0),
            "title": header.get("title", ""),
        }
        lines[0] = json.dumps(new_header, ensure_ascii=False)
        return "\n".join(lines)

    if version == 3 and isinstance(header.get("term"), dict):
        term = header["term"]
        new_header = {
            "version": 2,
            "width": term.get("cols", 120),
            "height": term.get("rows", 40),
            "timestamp": header.get("timestamp", 0),
            "title": header.get("title", ""),
        }
        event_lines = lines[1:]
        converted_events: list[str] = []
        elapsed = 0.0
        for line in event_lines:
            line = line.strip()
            if not line.startswith("["):
                continue
            try:
                delta, event_type, data = json.loads(line)
            except (json.JSONDecodeError, ValueError, TypeError):
                continue
            elapsed = round(elapsed + float(delta), 4)
            converted_events.append(json.dumps([elapsed, event_type, data], ensure_ascii=False))
        lines = [json.dumps(new_header, ensure_ascii=False), *converted_events]
        return "\n".join(lines) + ("\n" if converted_events else "")

    return transcript


def detect_recording_format(transcript: str | None) -> str:
    if not transcript:
        return "empty"
    first = transcript.split("\n", 1)[0].strip()
    if first.startswith("{") and '"version"' in first:
        return "asciicast"
    return "text"
