import asyncio
import json
import re
from dataclasses import dataclass

import httpx
from loguru import logger

from src.contracts import JobPosting, MatchResult, UserProfile


@dataclass
class MatcherConfig:
    model: str = "gemma3:12b"
    ollama_url: str = "http://localhost:11434"
    request_delay_seconds: float = 2.0
    timeout_seconds: int = 120


class OllamaClient:
    def __init__(self, base_url: str, timeout: int):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def generate(self, model: str, prompt: str) -> str:
        url = f"{self.base_url}/api/generate"
        payload = {"model": model, "prompt": prompt, "stream": False}

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()
            return data.get("response", "")


class SemanticMatcher:
    def __init__(self, profile: UserProfile, config: MatcherConfig | None = None):
        self.profile = profile
        self.config = config or MatcherConfig()
        self._last_call_time: float = 0
        self._client = OllamaClient(self.config.ollama_url, self.config.timeout_seconds)

    async def evaluate(self, job: JobPosting) -> MatchResult:
        await self._rate_limit()

        logger.info(f"Evaluating job: {job.title} at {job.company} (ID: {job.id})")
        prompt = self._build_prompt(job)

        try:
            response = await self._query_ollama(prompt)
            result = self._parse_response(job.id, response)
            logger.info(f"Match result for {job.id}: score={result.score:.2f}")
            return result
        except httpx.ConnectError:
            logger.error("Ollama is not running or not reachable")
            return self._default_error_result(job.id, "Ollama connection failed")
        except httpx.TimeoutException:
            logger.error("Ollama request timed out")
            return self._default_error_result(job.id, "Ollama request timed out")
        except Exception as e:
            logger.error(f"Failed to evaluate job {job.id}: {e}", exc_info=True)
            return self._default_error_result(job.id, str(e))

    def _default_error_result(self, job_id: str, reason: str) -> MatchResult:
        return MatchResult(
            job_id=job_id,
            score=0.0,
            reasoning=f"Evaluation failed: {reason}",
        )

    async def _rate_limit(self) -> None:
        import time

        current_time = time.time()
        elapsed = current_time - self._last_call_time
        if elapsed < self.config.request_delay_seconds:
            await asyncio.sleep(self.config.request_delay_seconds - elapsed)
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

    async def _query_ollama(self, prompt: str) -> str:
        logger.debug("Sending request to Ollama")
        response = await self._client.generate(self.config.model, prompt)
        logger.debug(f"Ollama response (first 500 chars): {response[:500]}")
        return response

    def _parse_response(self, job_id: str, response: str) -> MatchResult:
        try:
            response = response.strip()
            logger.debug(f"Parsing response for job {job_id}: {response[:300]}...")

            if response.startswith("```"):
                lines = response.split("\n")
                response = "\n".join(lines[1:-1])
                logger.debug("Stripped markdown code fence from response")

            data = json.loads(response)
            logger.debug(f"Parsed JSON data: score={data.get('score')}")

            return MatchResult(
                job_id=job_id,
                score=float(data.get("score", 0.0)),
                reasoning=data.get("reasoning", ""),
                capability_matches=data.get("capability_matches", []),
                gaps=data.get("gaps", []),
                bridge_suggestions=data.get("bridge_suggestions", []),
            )

        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse response as JSON: {e}")
            logger.warning(f"Response was: {response[:500]}")
            score = self._extract_score_fallback(response)
            logger.info(f"Fallback score extraction got: {score}")
            return MatchResult(
                job_id=job_id,
                score=score,
                reasoning=response[:500],
            )

    def _extract_score_fallback(self, response: str) -> float:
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
