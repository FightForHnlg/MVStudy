"""experiments domain：runs, run_outputs

Revision ID: 0009_experiments_runs
Revises: 0008_case_algorithms
Create Date: 2026-12-14

20 号票：runs 作持久任务队列（行锁 SKIP LOCKED 领取），run_outputs 与
终态同事务登记。字段来源 docs/database.md:46-47。

编号沿革：algorithms 由 13 号票 0007_algorithms 建出；case_algorithms 由
14 号票 0008_case_algorithms 建出（含双外键与过渡种子）。本迁移原为
0008_experiments_runs 且自带 case_algorithms，与 14 号票撞号、重复建表，
故顺延为 0009 并删去 case_algorithms，只建 runs/run_outputs。
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009_experiments_runs"
down_revision = "0008_case_algorithms"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("class_id", sa.Text(), nullable=True),
        sa.Column("case_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("algorithm_id", sa.Text(), nullable=False),
        sa.Column("algorithm_version", sa.Text(), nullable=False),
        sa.Column("input_file_id", sa.Text(), nullable=False),
        sa.Column("params_json", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("started_at", sa.Text(), nullable=True),
        sa.Column("ended_at", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("timeout_s", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("lease_owner", sa.Text(), nullable=True),
        sa.Column("detail_json", postgresql.JSONB(), nullable=True),
        sa.Column("outputs_json", postgresql.JSONB(), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["users.user_id"], name="fk_runs_owner"),
        sa.ForeignKeyConstraint(["class_id"], ["classes.class_id"], name="fk_runs_class"),
        sa.ForeignKeyConstraint(["input_file_id"], ["files.file_id"], name="fk_runs_input_file"),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_index("ix_runs_status_created", "runs", ["status", "created_at"], unique=False)
    op.create_index("ix_runs_owner", "runs", ["owner_id"], unique=False)
    op.create_table(
        "run_outputs",
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("file_id", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["runs.run_id"], name="fk_run_outputs_run"),
        sa.PrimaryKeyConstraint("run_id", "file_id"),
        sa.UniqueConstraint("run_id", "file_id", name="uq_run_output_file"),
    )


def downgrade() -> None:
    op.drop_table("run_outputs")
    op.drop_index("ix_runs_owner", table_name="runs")
    op.drop_index("ix_runs_status_created", table_name="runs")
    op.drop_table("runs")
