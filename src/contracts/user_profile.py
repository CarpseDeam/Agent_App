from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(slots=True)
class Capability:
    name: str
    evidence: list[str] = field(default_factory=list)
    transferable_to: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Experience:
    title: str
    company: str
    start_date: str
    end_date: str | None = None
    highlights: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Project:
    name: str
    description: str
    technologies: list[str] = field(default_factory=list)


@dataclass(slots=True)
class UserProfile:
    name: str
    email: str
    phone: str
    github: str
    linkedin: str
    summary: str
    capabilities: list[Capability] = field(default_factory=list)
    experience: list[Experience] = field(default_factory=list)
    projects: list[Project] = field(default_factory=list)
    skills: dict[str, list[str]] = field(default_factory=dict)
    target_roles: list[str] = field(default_factory=list)
    deal_breakers: list[str] = field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: Path) -> "UserProfile":
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        capabilities = [
            Capability(
                name=c["name"],
                evidence=c.get("evidence", []),
                transferable_to=c.get("transferable_to", []),
            )
            for c in data.get("capabilities", [])
        ]

        experience = [
            Experience(
                title=e["title"],
                company=e["company"],
                start_date=e["start_date"],
                end_date=e.get("end_date"),
                highlights=e.get("highlights", []),
            )
            for e in data.get("experience", [])
        ]

        projects = [
            Project(
                name=p["name"],
                description=p["description"],
                technologies=p.get("technologies", []),
            )
            for p in data.get("projects", [])
        ]

        return cls(
            name=data.get("name", ""),
            email=data.get("email", ""),
            phone=data.get("phone", ""),
            github=data.get("github", ""),
            linkedin=data.get("linkedin", ""),
            summary=data.get("summary", ""),
            capabilities=capabilities,
            experience=experience,
            projects=projects,
            skills=data.get("skills", {}),
            target_roles=data.get("target_roles", []),
            deal_breakers=data.get("deal_breakers", []),
        )

    def to_yaml_string(self) -> str:
        lines = [
            f"Name: {self.name}",
            f"Summary: {self.summary}",
            "",
            "Target Roles:",
        ]
        for role in self.target_roles:
            lines.append(f"  - {role}")

        lines.extend(["", "Deal Breakers:"])
        for db in self.deal_breakers:
            lines.append(f"  - {db}")

        lines.extend(["", "Capabilities:"])
        for cap in self.capabilities:
            lines.append(f"  {cap.name}:")
            lines.append("    Evidence:")
            for ev in cap.evidence:
                lines.append(f"      - {ev}")
            lines.append("    Transferable To:")
            for tt in cap.transferable_to:
                lines.append(f"      - {tt}")

        lines.extend(["", "Experience:"])
        for exp in self.experience:
            lines.append(f"  {exp.title} at {exp.company} ({exp.start_date} - {exp.end_date or 'Present'}):")
            for h in exp.highlights:
                lines.append(f"    - {h}")

        lines.extend(["", "Projects:"])
        for proj in self.projects:
            lines.append(f"  {proj.name}: {proj.description}")
            lines.append(f"    Technologies: {', '.join(proj.technologies)}")

        lines.extend(["", "Skills:"])
        for level, skills in self.skills.items():
            lines.append(f"  {level.title()}: {', '.join(skills)}")

        return "\n".join(lines)
