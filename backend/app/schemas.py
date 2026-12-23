from typing import Annotated, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    password: SecretStr = Field(min_length=6, max_length=128)

    @field_validator("password")
    @classmethod
    def check_password(cls, value):
        if not value.get_secret_value().strip():
            raise ValueError("密码不能为空")
        return value


class Registration(Credentials):
    confirm_password: SecretStr


class Access(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class Student(Input):
    model_config = ConfigDict(str_strip_whitespace=True, str_max_length=90)
    interests: list[Annotated[str, StringConstraints(strip_whitespace=True,min_length=1,max_length=20)]] = Field(default_factory=list,max_length=12)
    nickname: str = ""
    grade: str = ""
    college: str = ""
    major: str = ""
    class_name: str = ""


class Account(Student):
    username: str


class Upload(Input):
    filename: str = Field(min_length=1, max_length=255)
    encoded: str


class AttachmentInfo(BaseModel):
    id: int
    filename: str
    size: int | None


class NoticeInput(Input):
    title: str = Field(max_length=90)
    attachment: Upload | None = None
    source_url: str | None = Field(default=None, max_length=8192)
    body: str = Field(default="", max_length=20000, validate_default=True)

    @field_validator("source_url")
    @classmethod
    def check_url(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value.lower().startswith(("http://", "https://")) or any(
            c.isspace() or ord(c) < 32 or c == "\\" for c in value
        ):
            raise ValueError("请填写完整的 HTTP 或 HTTPS 链接")
        parsed = AnyHttpUrl(value)
        if not parsed.host or parsed.username or parsed.password or value.split("://", 1)[1].startswith("/"):
            raise ValueError("链接须包含主机名且不能携带账号密码")
        return value  # 保留查询参数顺序、编码和页内锚点

    @field_validator("title", "body")
    @classmethod
    def check_content(cls, value: str, info) -> str:
        extra = info.data.get("attachment") or info.data.get("source_url")
        if not value.strip() and not (info.field_name == "body" and extra):
            raise ValueError("不能只输入空白字符")
        return value


class TaskView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    notice_id: int | None
    title: str
    deadline: int | None
    completed_at: int | None


class TaskUpdate(Input):
    done: bool


class Removal(Input):
    token: str
    action: Literal["keep","delete","only"]


class NoticeChange(Input):
    reanalyze: bool = False
    category: Literal["pending","required","optional","info"] | None = None
    deadline: int | None = Field(default=None, ge=0, le=253402300799)
    reason: str = Field(default="人工核对", max_length=300)
    starred: bool | None = None
    applies: bool | None = None


class NoticeSummary(BaseModel):
    id: int
    title: str
    category: str
    starred: bool
    applies: bool | None
    source: str


class SupplementInput(Input):
    body: str = Field(min_length=1, max_length=20000)

    @field_validator("body")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("补录正文不能为空")
        return value


class SupplementInfo(BaseModel):
    id: int
    body: str
    created_at: int


class Evidence(BaseModel):
    id: int
    merge_reason: str | None
    source_url: str | None
    supplements: list[SupplementInfo]
    attachments: list[AttachmentInfo]
    source: str
    sender: str | None
    sent_at: int
    body: str


class NoticeDetail(NoticeSummary):
    messages: list[Evidence]
    task: TaskView | None
    analysis: dict
    deadline: int | None
    revisions: list[dict]
