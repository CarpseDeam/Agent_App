import asyncio
import json
import subprocess
from dataclasses import dataclass

from loguru import logger

from src.contracts import JobPosting, MatchResult, UserProfile


@dataclass
class GeneratorConfig:
    timeout_seconds: int = 90


class CoverLetterGenerator:
    def __init__(self, profile: UserProfile, config: GeneratorConfig | None = None):
        self.profile = profile
        self.config = config or GeneratorConfig()

    async def generate(
        self, job: JobPosting, match: MatchResult, style: str = "professional"
    ) -> str:
        prompt = self._build_prompt(job, match, style)

        try:
            return await self._query_claude(prompt)
        except Exception as e:
            logger.error(f"Failed to generate cover letter: {e}")
            return f"Cover letter generation failed: {str(e)}"

    def _build_prompt(self, job: JobPosting, match: MatchResult, style: str) -> str:
        profile_yaml = self.profile.to_yaml_string()
        capability_matches = "\n".join(f"- {c}" for c in match.capability_matches)
        bridge_suggestions = "\n".join(f"- {b}" for b in match.bridge_suggestions)
        gaps = "\n".join(f"- {g}" for g in match.gaps)

        style_instructions = self._get_style_instructions(style)

        return f"""Write a compelling cover letter for this job application.

CANDIDATE PROFILE:
{profile_yaml}

JOB DETAILS:
Title: {job.title}
Company: {job.company}
Description Summary:
{job.description[:2000]}

MATCH ANALYSIS:
Score: {match.score:.2f}

Capability Matches:
{capability_matches}

Gaps to Address:
{gaps}

Bridge Suggestions (how to frame experience):
{bridge_suggestions}

STYLE: {style}
{style_instructions}

CRITICAL INSTRUCTIONS:
1. Lead with the strongest capability matches
2. Use bridge suggestions to frame non-traditional experience positively
3. Address gaps honestly but pivot to learning ability and track record
4. Highlight the electrician-to-engineer path as evidence of adaptability
5. Keep it concise (3-4 paragraphs max)
6. Do not use generic phrases like "I am writing to express my interest"
7. Do not lie or exaggerate - only reference actual experience from the profile
8. End with a specific call to action

NON-TRADITIONAL BACKGROUND FRAMING:
- Electrical troubleshooting -> systematic debugging mindset
- Self-taught path -> demonstrated ability to learn complex systems independently
- Career transition -> strong motivation and commitment to software engineering
- Air Force background -> discipline, reliability, working under pressure

Write the cover letter now. Output ONLY the cover letter text, no explanations."""

    def _get_style_instructions(self, style: str) -> str:
        styles = {
            "professional": """
Professional tone. Formal but not stiff. Focus on concrete achievements and metrics.
Use industry terminology appropriately. Keep sentences clear and direct.""",
            "conversational": """
Friendly but professional tone. Show personality while maintaining competence.
Use contractions naturally. Let enthusiasm for the role come through.""",
            "technical": """
Technical depth. Lead with specific technologies and implementations.
Include relevant metrics (latency, scale, uptime). Speak engineer-to-engineer.""",
            "startup": """
Energetic and direct. Emphasize adaptability and wearing multiple hats.
Show you can move fast and ship. Highlight end-to-end ownership.""",
        }
        return styles.get(style, styles["professional"])

    async def _query_claude(self, prompt: str) -> str:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._run_claude_cli, prompt)

    def _run_claude_cli(self, prompt: str) -> str:
        try:
            result = subprocess.run(
                ["claude", "-p", prompt, "--output-format", "json"],
                capture_output=True,
                text=True,
                timeout=self.config.timeout_seconds,
            )

            if result.returncode != 0:
                logger.error(f"Claude CLI error: {result.stderr}")
                raise RuntimeError(f"Claude CLI failed: {result.stderr}")

            response_data = json.loads(result.stdout)
            return response_data.get("result", "")

        except subprocess.TimeoutExpired:
            raise RuntimeError("Claude CLI timed out")
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Failed to parse Claude CLI output: {e}")

    async def generate_talking_points(
        self, job: JobPosting, match: MatchResult
    ) -> list[str]:
        prompt = self._build_talking_points_prompt(job, match)

        try:
            response = await self._query_claude(prompt)
            return self._parse_talking_points(response)
        except Exception as e:
            logger.error(f"Failed to generate talking points: {e}")
            return []

    def _build_talking_points_prompt(self, job: JobPosting, match: MatchResult) -> str:
        profile_yaml = self.profile.to_yaml_string()

        return f"""Generate interview talking points for this job.

CANDIDATE PROFILE:
{profile_yaml}

JOB:
Title: {job.title}
Company: {job.company}

MATCH ANALYSIS:
Capability Matches: {', '.join(match.capability_matches)}
Gaps: {', '.join(match.gaps)}
Bridge Suggestions: {', '.join(match.bridge_suggestions)}

Generate 5-7 concise talking points that:
1. Connect candidate experience to job requirements
2. Prepare responses for likely gap-related questions
3. Highlight unique value from non-traditional background

Format as a simple list, one point per line, starting with a dash.
Be specific and reference actual experience."""

    def _parse_talking_points(self, response: str) -> list[str]:
        points = []
        for line in response.strip().split("\n"):
            line = line.strip()
            if line.startswith("-"):
                points.append(line.lstrip("- "))
            elif line.startswith("*"):
                points.append(line.lstrip("* "))
            elif line and not line[0].isdigit():
                continue
            elif line:
                clean = line.lstrip("0123456789.)")
                if clean.strip():
                    points.append(clean.strip())
        return points[:7]
