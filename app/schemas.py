from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.security import parse_host_port, validate_dns_name

MONITOR_TYPES = {"http", "tcp", "dns", "ssl"}


def validate_target_for_type(monitor_type: str, target: str) -> str:
    if monitor_type == "http":
        from pydantic import HttpUrl

        return str(HttpUrl(target))
    if monitor_type == "tcp":
        parse_host_port(target, 0, require_port=True)
        return target
    if monitor_type == "ssl":
        parse_host_port(target, 443)
        return target
    if monitor_type == "dns":
        return validate_dns_name(target)
    raise ValueError("type must be http, tcp, dns, or ssl")


class MonitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: str = "http"
    target: str = Field(min_length=1, max_length=2048)
    interval_seconds: int | None = Field(default=None, ge=1, le=86400)
    timeout_seconds: int = Field(default=10, ge=1, le=120)
    expected_status: int = Field(default=200, ge=100, le=599)
    expected_keyword: str | None = Field(default=None, max_length=250)
    expected_value: str | None = Field(default=None, max_length=255)
    is_active: bool = True
    is_public: bool = True

    @field_validator("type")
    @classmethod
    def valid_type(cls, value: str) -> str:
        if value not in MONITOR_TYPES:
            raise ValueError("type must be http, tcp, dns, or ssl")
        return value

    @model_validator(mode="after")
    def valid_target(self):
        self.target = validate_target_for_type(self.type, self.target)
        return self


class MonitorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    type: str | None = None
    target: str | None = Field(default=None, min_length=1, max_length=2048)
    interval_seconds: int | None = Field(default=None, ge=1, le=86400)
    timeout_seconds: int | None = Field(default=None, ge=1, le=120)
    expected_status: int | None = Field(default=None, ge=100, le=599)
    expected_keyword: str | None = Field(default=None, max_length=250)
    expected_value: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    is_public: bool | None = None

    @field_validator("type")
    @classmethod
    def valid_type(cls, value: str | None) -> str | None:
        if value is not None and value not in MONITOR_TYPES:
            raise ValueError("type must be http, tcp, dns, or ssl")
        return value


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
    expected_value: str | None
    is_active: bool
    is_public: bool
