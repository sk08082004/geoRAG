
"""create versioned knowledge base schema

Revision ID: dde87948a428
Revises: 5db5f5bb5056
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "dde87948a428"
down_revision: Union[str, Sequence[str], None] = "5db5f5bb5056"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def assert_tables_empty(table_names: list[str], operation: str) -> None:
    """Stop a destructive schema transformation if any listed table has rows."""
    connection = op.get_bind()

    for table_name in table_names:
        count = connection.execute(
            sa.text(f"SELECT COUNT(*) FROM {table_name}")
        ).scalar_one()

        if count > 0:
            raise RuntimeError(
                f"Cannot {operation}: table '{table_name}' "
                f"contains {count} records. Migration stopped safely."
            )


def upgrade() -> None:
    """Upgrade the empty prototype schema to the versioned knowledge base."""

    assert_tables_empty(
        ["documents", "document_pages", "document_chunks"],
        "upgrade to the versioned knowledge base schema",
    )

    op.create_table(
        "document_versions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("document_id", sa.String(length=32), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("page_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("extracted_characters", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("publication_date", sa.Date(), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("status", sa.String(length=30), server_default=sa.text("'pending'"), nullable=False),
        sa.Column(
            "processing_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_document_version_status",
        ),
        sa.CheckConstraint("file_size_bytes > 0", name="ck_file_size_positive"),
        sa.CheckConstraint("page_count >= 0", name="ck_page_count_nonnegative"),
        sa.CheckConstraint("version_number > 0", name="ck_version_number_positive"),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_document_versions_document_id_documents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_id", "version_number", name="uq_document_version_number"),
        sa.UniqueConstraint("sha256"),
    )

    op.create_index(
        op.f("ix_document_versions_document_id"),
        "document_versions",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_versions_publication_date",
        "document_versions",
        ["publication_date"],
        unique=False,
    )
    op.create_index(
        "ix_document_versions_status",
        "document_versions",
        ["status"],
        unique=False,
    )

    op.create_table(
        "ingestion_jobs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=30), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("stage", sa.String(length=50), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("attempt_number", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "processing_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_ingestion_job_status",
        ),
        sa.CheckConstraint("attempt_number > 0", name="ck_ingestion_attempt_positive"),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["document_versions.id"],
            name="fk_ingestion_jobs_version_id_document_versions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_ingestion_jobs_status_created",
        "ingestion_jobs",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ingestion_jobs_version_id"),
        "ingestion_jobs",
        ["version_id"],
        unique=False,
    )

    op.add_column(
        "document_chunks",
        sa.Column("version_id", sa.String(length=32), nullable=False),
    )
    op.drop_index(op.f("ix_document_chunks_document_id"), table_name="document_chunks")
    op.drop_constraint(op.f("uq_document_chunk"), "document_chunks", type_="unique")

    op.create_index(
        "ix_document_chunks_page_range",
        "document_chunks",
        ["version_id", "start_page", "end_page"],
        unique=False,
    )
    op.create_index(
        op.f("ix_document_chunks_version_id"),
        "document_chunks",
        ["version_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_version_chunk",
        "document_chunks",
        ["version_id", "chunk_index"],
    )

    op.drop_constraint(
        op.f("document_chunks_document_id_fkey"),
        "document_chunks",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_document_chunks_version_id_document_versions",
        "document_chunks",
        "document_versions",
        ["version_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_column("document_chunks", "document_id")

    op.add_column(
        "document_pages",
        sa.Column("version_id", sa.String(length=32), nullable=False),
    )
    op.add_column(
        "document_pages",
        sa.Column(
            "character_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )

    op.drop_index(op.f("ix_document_pages_document_id"), table_name="document_pages")
    op.drop_constraint(op.f("uq_document_page"), "document_pages", type_="unique")

    op.create_index(
        op.f("ix_document_pages_version_id"),
        "document_pages",
        ["version_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_version_page",
        "document_pages",
        ["version_id", "page_number"],
    )

    op.drop_constraint(
        op.f("document_pages_document_id_fkey"),
        "document_pages",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_document_pages_version_id_document_versions",
        "document_pages",
        "document_versions",
        ["version_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_column("document_pages", "document_id")

    op.add_column("documents", sa.Column("country", sa.String(length=100), nullable=True))
    op.add_column(
        "documents",
        sa.Column("issuing_organization", sa.String(length=255), nullable=True),
    )
    op.add_column("documents", sa.Column("document_type", sa.String(length=100), nullable=True))
    op.add_column("documents", sa.Column("subject", sa.String(length=255), nullable=True))
    op.add_column(
        "documents",
        sa.Column(
            "language",
            sa.String(length=50),
            server_default=sa.text("'English'"),
            nullable=False,
        ),
    )
    op.add_column("documents", sa.Column("source_url", sa.Text(), nullable=True))
    op.add_column(
        "documents",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column(
        "documents",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )

    op.create_index(op.f("ix_documents_title"), "documents", ["title"], unique=False)

    op.drop_column("documents", "page_count")
    op.drop_column("documents", "filename")
    op.drop_column("documents", "uploaded_at")
    op.drop_column("documents", "size_bytes")
    op.drop_column("documents", "extracted_characters")


def downgrade() -> None:
    """Restore the prototype schema only when the knowledge base is empty."""

    assert_tables_empty(
        [
            "documents",
            "document_versions",
            "document_pages",
            "document_chunks",
            "ingestion_jobs",
        ],
        "downgrade to the prototype schema",
    )

    op.add_column(
        "documents",
        sa.Column("extracted_characters", sa.INTEGER(), autoincrement=False, nullable=False),
    )
    op.add_column(
        "documents",
        sa.Column("size_bytes", sa.BIGINT(), autoincrement=False, nullable=False),
    )
    op.add_column(
        "documents",
        sa.Column(
            "uploaded_at",
            postgresql.TIMESTAMP(timezone=True),
            autoincrement=False,
            nullable=False,
        ),
    )
    op.add_column(
        "documents",
        sa.Column("filename", sa.VARCHAR(length=255), autoincrement=False, nullable=False),
    )
    op.add_column(
        "documents",
        sa.Column("page_count", sa.INTEGER(), autoincrement=False, nullable=False),
    )

    op.drop_index(op.f("ix_documents_title"), table_name="documents")
    op.drop_column("documents", "updated_at")
    op.drop_column("documents", "created_at")
    op.drop_column("documents", "source_url")
    op.drop_column("documents", "language")
    op.drop_column("documents", "subject")
    op.drop_column("documents", "document_type")
    op.drop_column("documents", "issuing_organization")
    op.drop_column("documents", "country")

    op.add_column(
        "document_pages",
        sa.Column("document_id", sa.VARCHAR(length=32), autoincrement=False, nullable=False),
    )
    op.drop_constraint(
        "fk_document_pages_version_id_document_versions",
        "document_pages",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("document_pages_document_id_fkey"),
        "document_pages",
        "documents",
        ["document_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint("uq_version_page", "document_pages", type_="unique")
    op.drop_index(op.f("ix_document_pages_version_id"), table_name="document_pages")
    op.create_unique_constraint(
        op.f("uq_document_page"),
        "document_pages",
        ["document_id", "page_number"],
        postgresql_nulls_not_distinct=False,
    )
    op.create_index(
        op.f("ix_document_pages_document_id"),
        "document_pages",
        ["document_id"],
        unique=False,
    )
    op.drop_column("document_pages", "character_count")
    op.drop_column("document_pages", "version_id")

    op.add_column(
        "document_chunks",
        sa.Column("document_id", sa.VARCHAR(length=32), autoincrement=False, nullable=False),
    )
    op.drop_constraint(
        "fk_document_chunks_version_id_document_versions",
        "document_chunks",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("document_chunks_document_id_fkey"),
        "document_chunks",
        "documents",
        ["document_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint("uq_version_chunk", "document_chunks", type_="unique")
    op.drop_index(op.f("ix_document_chunks_version_id"), table_name="document_chunks")
    op.drop_index("ix_document_chunks_page_range", table_name="document_chunks")
    op.create_unique_constraint(
        op.f("uq_document_chunk"),
        "document_chunks",
        ["document_id", "chunk_index"],
        postgresql_nulls_not_distinct=False,
    )
    op.create_index(
        op.f("ix_document_chunks_document_id"),
        "document_chunks",
        ["document_id"],
        unique=False,
    )
    op.drop_column("document_chunks", "version_id")

    op.drop_index(op.f("ix_ingestion_jobs_version_id"), table_name="ingestion_jobs")
    op.drop_index("ix_ingestion_jobs_status_created", table_name="ingestion_jobs")
    op.drop_table("ingestion_jobs")

    op.drop_index("ix_document_versions_status", table_name="document_versions")
    op.drop_index("ix_document_versions_publication_date", table_name="document_versions")
    op.drop_index(op.f("ix_document_versions_document_id"), table_name="document_versions")
    op.drop_table("document_versions")
