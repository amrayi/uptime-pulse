from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class MonitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: str = "http"
    target: str = Field(min_length=1, max_length=2048)
    interval_seconds: int | None = Field(default=None, ge=1, le=86400)
    timeout_seconds: int = Field(default=10, ge=1, le=120)
    expected_status: int = Field(default=200, ge=100, le=599)
    expected_keyword: str | None = Field(default=None, max_length=250)
    is_active: bool = True
    is_public: bool = True

    @field_validator("type")
    @classmethod
    def http_only(cls, value: str) -> str:
        if value != "http":
            raise ValueError("Only HTTP monitors are supported in this release")
        return value

    @field_validator("target")
    @classmethod
    def valid_url(cls, value: str) -> str:
        parsed = HttpUrl(value)
        return str(parsed)


class MonitorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    target: str | None = Field(default=None, min_length=1, max_length=2048)
    interval_seconds: int | None = Field(default=None, ge=1, le=86400)
    timeout_seconds: int | None = Field(default=None, ge=1, le=120)
    expected_status: int | None = Field(default=None, ge=100, le=599)
    expected_keyword: str | None = Field(default=None, max_length=250)
    is_active: bool | None = None
    is_public: bool | None = None


class MonitorRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    type: str
    target: str
    interval_seconds: int
    timeout_seconds: int
    expected_status: int
    expected_keyword: str | None
    is_active: bool
    is_public: bool
