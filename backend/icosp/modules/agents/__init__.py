"""Public lifecycle hooks for Agent and workflow draft metadata."""
from sqlalchemy import text


def mark_draft_edited(conn, owner, app_id):
    """Refresh the directory timestamp after editing separately revisioned draft content."""
    conn.execute(text("UPDATE agent_app SET updated_at=clock_timestamp() WHERE id=:id AND owner_id=:owner"),
                 {"id": app_id, "owner": owner})
