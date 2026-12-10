from pydantic import BaseModel

SNAPSHOT_VERSION = 1

Numbers = dict[str, dict[str, int]]


class Stamp(BaseModel):
    files: int
    ahead: int | None


class Scaffold(BaseModel):
    stamps: dict[str, Stamp]

    @property
    def oldest_ahead(self) -> int:
        return max((stamp.ahead or 0 for stamp in self.stamps.values()), default=0)

    @property
    def files(self) -> int:
        return sum(stamp.files for stamp in self.stamps.values())


class ServiceSnapshot(BaseModel):
    measurements: Numbers = {}
    budget: Numbers = {}
    scaffold: Scaffold | None = None
    error: str | None = None


class Snapshot(BaseModel):
    version: int = SNAPSHOT_VERSION
    generated_at: str
    commit: str
    services: dict[str, ServiceSnapshot]
