from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import DangerousCommandRule, TerminalSessionRecord
from opsplatform_commercial.services.terminal_guard import invalidate_rules_cache, seed_default_rules

MAX_TRANSCRIPT = 2 * 1024 * 1024


class SecurityService:
    def ensure_rules(self, db: Session) -> None:
        seed_default_rules(db)

    def list_rules(self, db: Session) -> list[DangerousCommandRule]:
        self.ensure_rules(db)
        return db.query(DangerousCommandRule).order_by(DangerousCommandRule.id).all()

    def create_rule(self, db: Session, **fields) -> DangerousCommandRule:
        if db.query(DangerousCommandRule).filter(DangerousCommandRule.name == fields["name"]).first():
            raise ValueError("规则名称已存在")
        rule = DangerousCommandRule(**fields, is_builtin=False)
        db.add(rule)
        db.commit()
        db.refresh(rule)
        invalidate_rules_cache()
        return rule

    def update_rule(self, db: Session, rule_id: int, **fields) -> DangerousCommandRule:
        rule = db.query(DangerousCommandRule).filter(DangerousCommandRule.id == rule_id).first()
        if not rule:
            raise ValueError("规则不存在")
        for key, value in fields.items():
            if value is not None and hasattr(rule, key):
                setattr(rule, key, value)
        db.commit()
        db.refresh(rule)
        invalidate_rules_cache()
        return rule

    def delete_rule(self, db: Session, rule_id: int) -> None:
        rule = db.query(DangerousCommandRule).filter(DangerousCommandRule.id == rule_id).first()
        if not rule:
            raise ValueError("规则不存在")
        if rule.is_builtin:
            raise ValueError("内置规则不可删除，可禁用")
        db.delete(rule)
        db.commit()
        invalidate_rules_cache()

    def start_session_record(
        self, db: Session, user_id: int, host_id: int, ip_address: str | None
    ) -> TerminalSessionRecord:
        record = TerminalSessionRecord(
            user_id=user_id,
            host_id=host_id,
            ip_address=ip_address,
            status="active",
            recording_format="asciicast",
            transcript="",
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record

    def append_transcript(self, db: Session, record_id: int, text: str) -> None:
        if not text:
            return
        record = db.query(TerminalSessionRecord).filter(TerminalSessionRecord.id == record_id).first()
        if not record or record.status != "active":
            return
        current = record.transcript or ""
        if len(current) >= MAX_TRANSCRIPT:
            return
        allowed = MAX_TRANSCRIPT - len(current)
        record.transcript = current + text[:allowed]
        db.commit()

    def end_session_record(self, db: Session, record_id: int, status: str = "closed") -> None:
        record = db.query(TerminalSessionRecord).filter(TerminalSessionRecord.id == record_id).first()
        if not record:
            return
        record.status = status
        record.ended_at = datetime.now(timezone.utc)
        db.commit()

    def list_sessions(
        self,
        db: Session,
        *,
        user_id: int | None = None,
        host_id: int | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[TerminalSessionRecord], int]:
        q = db.query(TerminalSessionRecord)
        if user_id:
            q = q.filter(TerminalSessionRecord.user_id == user_id)
        if host_id:
            q = q.filter(TerminalSessionRecord.host_id == host_id)
        if status:
            q = q.filter(TerminalSessionRecord.status == status)
        total = q.count()
        items = (
            q.order_by(TerminalSessionRecord.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return items, total

    def get_session(self, db: Session, record_id: int) -> TerminalSessionRecord | None:
        return db.query(TerminalSessionRecord).filter(TerminalSessionRecord.id == record_id).first()


security_service = SecurityService()
