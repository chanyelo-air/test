from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ClusterNodeCreate(BaseModel):
    node_id: str = Field(min_length=1, max_length=128)
    role: str = Field(default="worker", pattern="^(manager|worker|builder)$")
    labels: dict = Field(default_factory=dict)
    ip_address: str = Field(min_length=1, max_length=45)
    docker_version: str | None = None
    total_cpus: float = 0
    total_memory_bytes: int = 0


class ClusterNodeUpdate(BaseModel):
    labels: dict | None = None
    role: str | None = Field(default=None, pattern="^(manager|worker|builder)$")


class ClusterNodeHeartbeat(BaseModel):
    used_cpus: float = 0
    used_memory_bytes: int = 0
    running_containers: int = 0


class ClusterNodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    node_id: str
    role: str
    labels: dict
    ip_address: str
    docker_version: str | None = None
    total_cpus: float
    total_memory_bytes: int
    used_cpus: float
    used_memory_bytes: int
    running_containers: int
    status: str
    last_seen_at: datetime
    registered_at: datetime


class NodeRegisterRequest(BaseModel):
    node_id: str = Field(min_length=1, max_length=128)
    role: str = Field(default="worker", pattern="^(manager|worker|builder)$")
    labels: dict = Field(default_factory=dict)
    ip_address: str = Field(min_length=1, max_length=45)
    docker_version: str | None = None
    total_cpus: float = 0
    total_memory_bytes: int = 0


class NodeRegisterResponse(BaseModel):
    node: ClusterNodeOut
    token: str


class ClusterNodeEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    node_id: str
    event_type: str
    message: str | None = None
    metadata: dict = Field(validation_alias="event_metadata")
    created_at: datetime
