from sqlalchemy.orm import Session

from app.models import AuditLog


def audit(db: Session, customer_id, actor: str, action: str, entity: str, entity_id, detail: dict | None = None) -> None:
    db.add(AuditLog(customer_id=customer_id, actor=str(actor), action=action, entity=entity,
                    entity_id=str(entity_id), detail=detail or {}))
