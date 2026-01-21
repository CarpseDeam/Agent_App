from dataclasses import dataclass, field


@dataclass(slots=True)
class MatchResult:
    job_id: str
    score: float
    reasoning: str = ""
    capability_matches: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    bridge_suggestions: list[str] = field(default_factory=list)
    reviewed: bool = False
    applied: bool = False
    dismissed: bool = False
    freshness_score: float = 0.0
    priority_score: float = 0.0

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "score": self.score,
            "reasoning": self.reasoning,
            "capability_matches": self.capability_matches,
            "gaps": self.gaps,
            "bridge_suggestions": self.bridge_suggestions,
            "reviewed": self.reviewed,
            "applied": self.applied,
            "dismissed": self.dismissed,
            "freshness_score": self.freshness_score,
            "priority_score": self.priority_score,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "MatchResult":
        return cls(
            job_id=data["job_id"],
            score=data["score"],
            reasoning=data.get("reasoning", ""),
            capability_matches=data.get("capability_matches", []),
            gaps=data.get("gaps", []),
            bridge_suggestions=data.get("bridge_suggestions", []),
            reviewed=bool(data.get("reviewed", False)),
            applied=bool(data.get("applied", False)),
            dismissed=bool(data.get("dismissed", False)),
            freshness_score=float(data.get("freshness_score", 0.0)),
            priority_score=float(data.get("priority_score", 0.0)),
        )
