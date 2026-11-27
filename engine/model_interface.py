"""Provider-neutral interface for bounded local proof-plan models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, runtime_checkable


@dataclass(frozen=True)
class ModelIdentity:
    provider: str
    name: str
    digest: str | None
    configuration: Mapping[str, Any]


@runtime_checkable
class ProofPlanModel(Protocol):
    """A model proposes JSON data; it never supplies executable Lean source."""

    def installed_models(self, timeout_seconds: int = 15) -> Mapping[str, Mapping[str, Any]]:
        ...

    def propose(
        self,
        model: str,
        prompt: str,
        schema: Mapping[str, Any],
        timeout_seconds: int = 300,
    ) -> tuple[str, Mapping[str, Any]]:
        ...


def require_model_interface(client):
    if not isinstance(client, ProofPlanModel):
        raise TypeError('model client does not implement the bounded proof-plan interface')
    return client
