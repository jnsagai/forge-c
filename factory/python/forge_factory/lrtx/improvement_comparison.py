"""Verify paired quality and speed evidence for factory changes and run comparisons."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..common import canonical_json, sha256_bytes

HEX = r"^[a-f0-9]{64}$"
IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"
Digest = Annotated[str, Field(pattern=HEX)]
Identifier = Annotated[str, Field(pattern=IDENTIFIER)]
Number = Annotated[int, Field(strict=True)] | Annotated[float, Field(strict=True, allow_inf_nan=False)]


class Measure(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Identifier
    unit: Identifier
    objective: Literal["quality", "speed"]
    better: Literal["higher", "lower"]
    baseline: Number
    candidate: Number
    minimum_improvement: Number = Field(gt=0)

    def gain(self) -> float:
        return (self.candidate - self.baseline) * (1 if self.better == "higher" else -1)


class Comparison(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_id: Literal["forge-c/improvement-comparison/1"] = Field(alias="schema")
    scope: Literal["paired-replay", "matched-live-runs"]
    baseline_order: Identifier
    candidate_order: Identifier
    candidate_runtime: Digest
    acceptance_policy: Digest
    paired_inputs: Digest
    experiment: Digest
    baseline_evidence: Digest
    candidate_evidence: Digest
    paired_items: int = Field(strict=True, gt=0)
    measures: list[Measure] = Field(min_length=2, max_length=32)
    sha256: Digest

    def outcome(self) -> dict:
        payload = self.model_dump(by_alias=True, exclude={"sha256"})
        if sha256_bytes(canonical_json(payload)) != self.sha256:
            raise ValueError("Comparison evidence changed")
        if self.baseline_order == self.candidate_order or self.baseline_evidence == self.candidate_evidence:
            raise ValueError("Comparison must bind distinct baseline and candidate results")
        if len({item.name for item in self.measures}) != len(self.measures):
            raise ValueError("Comparison measures must be unique")
        quality = [item for item in self.measures if item.objective == "quality"]
        speed = [item for item in self.measures if item.objective == "speed"]
        if not quality or not speed:
            raise ValueError("Comparison requires both quality and speed measurements")
        quality_regressions = [item.name for item in quality if item.gain() < 0]
        quality_gains = [item.name for item in quality if item.gain() >= item.minimum_improvement]
        speed_regressions = [item.name for item in speed if item.gain() < 0]
        speed_gains = [item.name for item in speed if item.gain() >= item.minimum_improvement]
        demonstrated = not quality_regressions and bool(quality_gains or (speed_gains and not speed_regressions))
        return {
            "evidence": self.sha256, "scope": self.scope, "paired_items": self.paired_items,
            "demonstrated": demonstrated, "quality_regressions": quality_regressions,
            "quality_gains": quality_gains, "speed_regressions": speed_regressions, "speed_gains": speed_gains,
        }
