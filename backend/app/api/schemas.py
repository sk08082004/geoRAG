from pydantic import BaseModel, Field, model_validator


class SearchRequest(BaseModel):
    query: str = Field(
        min_length=1,
        max_length=2000,
        description="Question or search query.",
    )

    limit: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Number of passages to return.",
    )

    document_id: str | None = Field(
        default=None,
        min_length=1,
    )

    version_id: str | None = Field(
        default=None,
        min_length=1,
    )


class AskRequest(SearchRequest):
    """Request model for evidence-grounded question answering."""

    @model_validator(mode="after")
    def validate_document_context(self):
        if self.version_id is not None and self.document_id is None:
            raise ValueError(
                "version_id requires document_id."
            )
        return self
