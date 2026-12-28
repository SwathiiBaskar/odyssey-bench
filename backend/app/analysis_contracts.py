"""Distinct graph contracts. Matrix artifacts are referenced by their analysis run."""
from typing import Literal
from pydantic import BaseModel


class StructuralConnectivityRepresentation(BaseModel):
    kind: Literal["structural"] = "structural"
    status: Literal["NOT_ESTIMABLE", "AVAILABLE"]
    edge_semantics: Literal["anatomical"] = "anatomical"
    directed: Literal[False] = False
    reason: str
    source: str | None = None
    provenance: str | None = None
    uncertainty: str = "Unavailable without a validated structural source."


class FunctionalConnectivityRepresentation(BaseModel):
    kind: Literal["functional"] = "functional"
    directed: Literal[False] = False
    edge_semantics: str = "Statistical dependence between observed signals"
    method: str
    uncertainty: str


class EffectiveConnectivityRepresentation(BaseModel):
    kind: Literal["effective"] = "effective"
    directed: Literal[True] = True
    edge_semantics: str = "Model-dependent directed predictive coefficient"
    method: str
    uncertainty: str = "Dependence-aware bootstrap of lagged rows"
