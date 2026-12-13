from app.domain.service_categories.entity import ServiceCategory
import uuid


class PsycopgServiceCategoryRepository:
    def __init__(self, conn) -> None:
        self._conn = conn

    def create(self, name: str, requires_jewelry_metrics: bool = False) -> ServiceCategory:
        new_id = uuid.uuid4()
        with self._conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    INSERT INTO service_categories (id, name, requires_jewelry_metrics)
                    VALUES (%s, %s, %s)
                    RETURNING id, name, requires_jewelry_metrics, created_at
                    """,
                    (new_id, name, requires_jewelry_metrics),
                )
            except Exception as exc:
                self._conn.rollback()
                text = str(exc).lower()
                if "duplicate key" in text or "unique" in text:
                    raise ValueError("Category with this name already exists") from exc
                raise
            row = cur.fetchone()
        self._conn.commit()
        return ServiceCategory(id=row[0], name=row[1], requires_jewelry_metrics=row[2], created_at=row[3])

    def list_all(self) -> list[ServiceCategory]:
        with self._conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, name, requires_jewelry_metrics, created_at
                FROM service_categories
                ORDER BY created_at DESC
                """
            )
            rows = cur.fetchall()
        return [
            ServiceCategory(id=row[0], name=row[1], requires_jewelry_metrics=row[2], created_at=row[3])
            for row in rows
        ]

    def update(self, category_id: uuid.UUID, name: str, requires_jewelry_metrics: bool = False) -> ServiceCategory:
        with self._conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    UPDATE service_categories
                    SET name = %s, requires_jewelry_metrics = %s
                    WHERE id = %s
                    RETURNING id, name, requires_jewelry_metrics, created_at
                    """,
                    (name, requires_jewelry_metrics, category_id),
                )
            except Exception as exc:
                self._conn.rollback()
                text = str(exc).lower()
                if "duplicate key" in text or "unique" in text:
                    raise ValueError("Category with this name already exists") from exc
                raise
            row = cur.fetchone()
        if row is None:
            self._conn.rollback()
            raise ValueError("Category not found")
        self._conn.commit()
        return ServiceCategory(id=row[0], name=row[1], requires_jewelry_metrics=row[2], created_at=row[3])

    def delete(self, category_id: uuid.UUID) -> None:
        with self._conn.cursor() as cur:
            cur.execute("DELETE FROM service_categories WHERE id = %s", (category_id,))
            affected = cur.rowcount
        if affected == 0:
            self._conn.rollback()
            raise ValueError("Category not found")
        self._conn.commit()
