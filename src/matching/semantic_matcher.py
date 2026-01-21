import asyncio
import json
import subprocess
from dataclasses import dataclass

from loguru import logger

from src.contracts import JobPosting, MatchResult, UserProfile


@dataclass
class MatcherConfig:
    claude_delay_seconds: float = 2.0
    timeout_seconds: int = 60


class SemanticMatcher:
    def __init__(self, profile: UserProfile, config: MatcherConfig | None = None):
        self.profile = profile
        self.config = config or MatcherConfig()
        self._last_call_time: float = 0

    async def evaluate(self, job: JobPosting) -> MatchResult:
        await self._rate_limit()

        prompt = self._build_prompt(job)

        try:
            response = await self._query_claude(prompt)
            return self._parse_response(job.id, response)
        except Exception as e:
            logger.error(f"Failed to evaluate job {job.id}: {e}")
            return MatchResult(
                job_id=job.id,
                score=0.0,
                reasoning=f"Evaluation failed: {str(e)}",
            )

    async def _rate_limit(self) -> None:
        import time

        current_time = time.time()
        elapsed = current_time - self._last_call_time
        if elapsed < self.config.claude_delay_seconds:
            await asyncio.sleep(self.config.claude_delay_seconds - elapsed)
        self._last_call_time = time.time()

    def _build_prompt(self, job: JobPosting) -> str:
        profile_yaml = self.profile.to_yaml_string()
        requirements_text = "\n".join(f"- {r}" for r in job.requirements)

        return f"""You are evaluating job fit for a candidate with a non-traditional background.
Focus on CAPABILITY TRANSFER, not keyword matching. This candidate has proven ability to learn and adapt.

CANDIDATE PROFILE:
{profile_yaml}

JOB POSTING:
Title: {job.title}
Company: {job.company}
Location: {job.location}
Remote Type: {job.remote_type}

Description:
{job.description[:3000]}

Requirements:
{requirements_text}

EVALUATION CRITERIA:
1. Can their existing skills transfer to this role? (electrician troubleshooting = systematic debugging)
2. Is their experience level appropriate? (2+ years professional Python experience)
3. Does it match their target roles? ({', '.join(self.profile.target_roles)})
4. Are there any deal-breakers? ({', '.join(self.profile.deal_breakers)})

CAPABILITY TRANSLATIONS TO CONSIDER:
- "Electrician troubleshooting" -> "Systematic debugging, reliability-focused mindset"
- "AI ingestion pipelines" -> "Data engineering, ETL, streaming architecture"
- "25k concurrent users" -> "High-scale distributed systems experience"
- "YOLOv8 tooling" -> "ML infrastructure, MLOps adjacent work"
- "Self-healing pipelines" -> "Reliability engineering, SRE principles"
- "Circuit breakers" -> "Fault tolerance, resilience patterns"

Score this job 0.0-1.0 where:
- 0.9-1.0: Excellent fit, strong capability match
- 0.7-0.89: Good fit, most capabilities transfer
- 0.5-0.69: Moderate fit, some gaps but learnable
- 0.3-0.49: Weak fit, significant gaps
- 0.0-0.29: Poor fit or contains deal-breakers

Respond ONLY with valid JSON (no markdown, no explanation outside JSON):
{{
  "score": 0.85,
  "reasoning": "Brief explanation of fit assessment",
  "capability_matches": ["list", "of", "matching", "capabilities"],
  "gaps": ["list", "of", "gaps"],
  "bridge_suggestions": ["how to frame experience to bridge gaps"]
}}"""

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

    def _parse_response(self, job_id: str, response: str) -> MatchResult:
        try:
            response = response.strip()
            if response.startswith("```"):
                lines = response.split("\n")
                response = "\n".join(lines[1:-1])

            data = json.loads(response)

            return MatchResult(
                job_id=job_id,
                score=float(data.get("score", 0.0)),
                reasoning=data.get("reasoning", ""),
                capability_matches=data.get("capability_matches", []),
                gaps=data.get("gaps", []),
                bridge_suggestions=data.get("bridge_suggestions", []),
            )

        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse Claude response: {e}")
            score = self._extract_score_fallback(response)
            return MatchResult(
                job_id=job_id,
                score=score,
                reasoning=response[:500],
            )

    def _extract_score_fallback(self, response: str) -> float:
        import re

        patterns = [
            r'"score"\s*:\s*([\d.]+)',
            r"score\s*[:=]\s*([\d.]+)",
            r"(\d\.\d+)\s*(?:out of|/)\s*1",
        ]

        for pattern in patterns:
            match = re.search(pattern, response, re.IGNORECASE)
            if match:
                try:
                    score = float(match.group(1))
                    if 0 <= score <= 1:
                        return score
                except ValueError:
                    continue

        return 0.5


class BatchMatcher:
    def __init__(self, matcher: SemanticMatcher, concurrency: int = 1):
        self.matcher = matcher
        self.concurrency = concurrency

    async def evaluate_batch(
        self, jobs: list[JobPosting], progress_callback=None
    ) -> list[MatchResult]:
        results = []
        total = len(jobs)

        for i, job in enumerate(jobs):
            result = await self.matcher.evaluate(job)
            results.append(result)

            if progress_callback:
                progress_callback(i + 1, total, job, result)

        return results
