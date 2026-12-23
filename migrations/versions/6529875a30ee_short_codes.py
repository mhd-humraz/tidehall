"""short_codes

Revision ID: 6529875a30ee
Revises: 9d0ec44e0d36
Create Date: 2026-12-23 11:33:59.390033

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "6529875a30ee"
down_revision = "9d0ec44e0d36"
branch_labels = None
depends_on = None


def upgrade():
    import secrets

    op.add_column("ticket", sa.Column("manual_code", sa.String(8)))
    conn = op.get_bind()
    seen = set()
    for tid in conn.execute(sa.text("SELECT id FROM ticket")).scalars().all():
        while True:
            code = "".join(
                secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8)
            )
            if code not in seen and not code.isalpha() and not code.isdigit():
                break
        seen.add(code)
        conn.execute(
            sa.text("UPDATE ticket SET manual_code=:code WHERE id=:tid"),
            dict(code=code, tid=tid),
        )
    with op.batch_alter_table("ticket") as batch:
        batch.alter_column("manual_code", existing_type=sa.String(8), nullable=False)
        batch.create_unique_constraint("uq_ticket_manual", ["manual_code"])


def downgrade():
    with op.batch_alter_table("ticket") as batch:
        batch.drop_constraint("uq_ticket_manual", type_="unique")
        batch.drop_column("manual_code")
