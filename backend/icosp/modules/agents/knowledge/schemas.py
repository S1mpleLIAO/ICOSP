from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from icosp.modules.identity.schemas import Input


Mode = Literal["vector", "fulltext", "hybrid"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Id = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
TopK = Annotated[int, Field(ge=1, le=50)]


class Chunking(Input):
    separator: str = Field(default="\n\n", min_length=1, max_length=64)
    normalize_whitespace: bool = True
    remove_urls_emails: bool = False
    chunk_size: int = Field(default=1024, ge=100, le=4000)
    chunk_overlap: int = Field(default=50, ge=0, le=1000)

    @model_validator(mode="after")
    def valid_overlap(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("重叠长度必须小于分段长度")
        return self


class AddDocuments(Chunking):
    upload_ids: list[Id] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def distinct(self):
        if len(set(self.upload_ids)) != len(self.upload_ids):
            raise ValueError("请勿重复添加同一文件")
        return self


class Create(AddDocuments):
    name: Name
    description: str = Field(default="", max_length=1000)
    upload_ids: list[Id] = Field(default_factory=list, max_length=20)
    model_id: Id | None = "siliconflow-bge-m3"
    mode: Mode = "hybrid"
    top_k: TopK = 5
    score_threshold: Score | None = None
    semantic_weight: Score = 0.7


class Edit(Input):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=1000)
    model_id: Id | None = None
    mode: Mode | None = None
    top_k: TopK | None = None
    score_threshold: Score | None = None
    semantic_weight: Score | None = None

    @model_validator(mode="after")
    def supplied(self):
        if not self.model_fields_set or any(getattr(self, key) is None for key in
                self.model_fields_set - {"model_id", "score_threshold"}):
            raise ValueError("请填写要更新的设置")
        return self


class Retrieve(Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    mode: Mode | None = None
    top_k: TopK | None = None
    score_threshold: Score | None = None
    semantic_weight: Score | None = None


class Toggle(Input):
    enabled: bool
