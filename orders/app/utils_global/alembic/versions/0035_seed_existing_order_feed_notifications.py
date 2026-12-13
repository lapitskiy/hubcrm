"""mark existing order feed events as read

Revision ID: 0035
Revises: 0034
Create Date: 2026-07-02
"""

from alembic import op

# revision identifiers, used by Alembic.
revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        WITH events AS (
          SELECT o.tenant_id, o.created_by_uuid AS recipient_user_uuid, 'status:' || h.id::text AS event_key
          FROM order_status_history h JOIN orders o ON o.id = h.order_id
          WHERE NULLIF(o.tenant_id, '') IS NOT NULL AND h.tenant_id = o.tenant_id
            AND NULLIF(o.created_by_uuid, '') IS NOT NULL AND NULLIF(h.created_by_uuid, '') IS NOT NULL
            AND h.created_by_uuid <> o.created_by_uuid
          UNION ALL
          SELECT o.tenant_id, o.created_by_uuid, 'issue:' || h.id::text
          FROM order_issue_history h JOIN orders o ON o.id = h.order_id
          WHERE NULLIF(o.tenant_id, '') IS NOT NULL AND h.tenant_id = o.tenant_id
            AND NULLIF(o.created_by_uuid, '') IS NOT NULL AND NULLIF(h.created_by_uuid, '') IS NOT NULL
            AND h.created_by_uuid <> o.created_by_uuid
          UNION ALL
          SELECT o.tenant_id, o.created_by_uuid, 'comment:' || h.id::text
          FROM order_comment_history h JOIN orders o ON o.id = h.order_id
          WHERE NULLIF(o.tenant_id, '') IS NOT NULL AND h.tenant_id = o.tenant_id
            AND NULLIF(o.created_by_uuid, '') IS NOT NULL AND NULLIF(h.created_by_uuid, '') IS NOT NULL
            AND h.created_by_uuid <> o.created_by_uuid
          UNION ALL
          SELECT o.tenant_id, o.created_by_uuid, 'photo:' || h.id::text
          FROM order_photo_history h JOIN orders o ON o.id = h.order_id
          WHERE NULLIF(o.tenant_id, '') IS NOT NULL AND h.tenant_id = o.tenant_id
            AND NULLIF(o.created_by_uuid, '') IS NOT NULL AND NULLIF(h.created_by_uuid, '') IS NOT NULL
            AND h.created_by_uuid <> o.created_by_uuid
        )
        INSERT INTO order_feed_notification_reads (tenant_id, id, recipient_user_uuid, event_key, read_at, created_at)
        SELECT
          tenant_id,
          (
            substr(md5(tenant_id || ':' || recipient_user_uuid || ':' || event_key), 1, 8) || '-' ||
            substr(md5(tenant_id || ':' || recipient_user_uuid || ':' || event_key), 9, 4) || '-' ||
            substr(md5(tenant_id || ':' || recipient_user_uuid || ':' || event_key), 13, 4) || '-' ||
            substr(md5(tenant_id || ':' || recipient_user_uuid || ':' || event_key), 17, 4) || '-' ||
            substr(md5(tenant_id || ':' || recipient_user_uuid || ':' || event_key), 21, 12)
          )::uuid,
          recipient_user_uuid,
          event_key,
          NOW(),
          NOW()
        FROM events
        ON CONFLICT (tenant_id, recipient_user_uuid, event_key) DO NOTHING
        """
    )


def downgrade() -> None:
    pass
