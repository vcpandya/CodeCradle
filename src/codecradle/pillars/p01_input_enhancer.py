"""Pillar 1: Input Enhancer — Clarify and structure user requests before Claude processes them.

Flow:
1. Classify the prompt (feature, bugfix, refactor, question, etc.)
2. Assess clarity (clear, ambiguous, incomplete)
3. If unclear → generate follow-up questions → block with questions
4. If clear → structure the request with explicit scope, constraints, acceptance criteria
5. Return structured context for Claude to work with
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum

import httpx


class PromptType(str, Enum):
    FEATURE = "feature"
    BUGFIX = "bugfix"
    REFACTOR = "refactor"
    QUESTION = "question"
    CONFIGURATION = "configuration"
    TESTING = "testing"
    DOCUMENTATION = "documentation"
    UNKNOWN = "unknown"


class ClarityLevel(str, Enum):
    CLEAR = "clear"
    AMBIGUOUS = "ambiguous"
    INCOMPLETE = "incomplete"


@dataclass
class PromptAnalysis:
    """Result of analyzing a user prompt."""

    original_prompt: str
    prompt_type: PromptType = PromptType.UNKNOWN
    clarity: ClarityLevel = ClarityLevel.CLEAR
    structured_request: str = ""
    follow_up_questions: list[str] = field(default_factory=list)
    identified_scope: list[str] = field(default_factory=list)
    missing_details: list[str] = field(default_factory=list)
    suggested_constraints: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)

    @property
    def needs_clarification(self) -> bool:
        return self.clarity != ClarityLevel.CLEAR


ANALYSIS_SYSTEM_PROMPT = """You are a prompt analyzer for a software development AI assistant. Your job is to analyze user requests and determine if they are clear enough to act on, or if they need clarification.

Analyze the user's prompt and respond with a JSON object (no markdown, no code fences) with these fields:

{
  "prompt_type": "feature|bugfix|refactor|question|configuration|testing|documentation|unknown",
  "clarity": "clear|ambiguous|incomplete",
  "follow_up_questions": ["question1", "question2"],
  "identified_scope": ["file or component that will be affected"],
  "missing_details": ["what information is missing"],
  "suggested_constraints": ["constraints to consider"],
  "acceptance_criteria": ["how to verify the change is correct"],
  "structured_request": "A clear, structured version of the user's request"
}

Rules for classification:
- "clear": The request has enough detail to act on. Scope is identifiable. Expected behavior is understood.
- "ambiguous": The request could be interpreted multiple ways. Key decisions are left unspecified.
- "incomplete": Critical information is missing (e.g., "fix the bug" without saying which bug).

Rules for follow-up questions:
- Only ask questions that materially affect the implementation
- Max 3 questions — focus on the most impactful unknowns
- Don't ask about things that can be reasonably inferred from context
- Don't ask follow-ups for simple, straightforward requests
- Questions like "add a button" or "fix the typo on line 5" are CLEAR — don't over-analyze

Rules for structured_request:
- Rewrite the user's request as a clear, actionable specification
- Include: what to do, where to do it, expected behavior
- Keep it concise — don't inflate simple requests"""


ENHANCEMENT_SYSTEM_PROMPT = """You are a request structurer for a software development AI assistant. Given a clear user request, produce a structured version that makes implicit requirements explicit.

Respond with a JSON object (no markdown, no code fences):

{
  "structured_request": "Clear, structured version of the request",
  "scope": ["files or components likely affected"],
  "constraints": ["technical constraints to keep in mind"],
  "acceptance_criteria": ["how to verify correctness"],
  "edge_cases": ["edge cases to handle"]
}

Keep it proportional to the request's complexity. A one-line fix gets a one-line structure. A feature gets more detail. Never inflate."""


class InputEnhancer:
    """Analyzes and enhances user prompts before Claude Code processes them."""

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-20250514"):
        self.api_key = api_key
        self.model = model
        self.api_url = "https://api.anthropic.com/v1/messages"

    async def analyze(self, prompt: str, cwd: str = "") -> PromptAnalysis:
        """Analyze a user prompt for clarity and completeness.

        Args:
            prompt: The raw user prompt.
            cwd: Current working directory for context.

        Returns:
            PromptAnalysis with classification and any follow-up questions.
        """
        # Short prompts that are clearly commands/questions — skip analysis
        if self._is_trivial(prompt):
            return PromptAnalysis(
                original_prompt=prompt,
                prompt_type=self._quick_classify(prompt),
                clarity=ClarityLevel.CLEAR,
                structured_request=prompt,
            )

        user_message = f"Working directory: {cwd}\n\nUser prompt:\n{prompt}"

        response = await self._call_claude(
            system=ANALYSIS_SYSTEM_PROMPT,
            user_message=user_message,
        )

        return self._parse_analysis(prompt, response)

    async def enhance(self, prompt: str, cwd: str = "") -> str:
        """Structure a clear prompt into an enhanced version with explicit requirements.

        Only called when the prompt is already clear (no follow-ups needed).
        Returns the structured request as additional context.
        """
        if self._is_trivial(prompt):
            return ""

        user_message = f"Working directory: {cwd}\n\nUser prompt:\n{prompt}"

        response = await self._call_claude(
            system=ENHANCEMENT_SYSTEM_PROMPT,
            user_message=user_message,
        )

        return self._format_enhancement(response)

    async def _call_claude(self, system: str, user_message: str) -> dict:
        """Make a lightweight Claude API call for prompt analysis."""
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

        payload = {
            "model": self.model,
            "max_tokens": 1024,
            "system": system,
            "messages": [{"role": "user", "content": user_message}],
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(self.api_url, headers=headers, json=payload)
            resp.raise_for_status()

        result = resp.json()
        text = result["content"][0]["text"]

        # Parse JSON from response (handle potential markdown fences)
        text = text.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

        return json.loads(text)

    def _parse_analysis(self, original: str, data: dict) -> PromptAnalysis:
        """Parse the Claude API response into a PromptAnalysis."""
        try:
            return PromptAnalysis(
                original_prompt=original,
                prompt_type=PromptType(data.get("prompt_type", "unknown")),
                clarity=ClarityLevel(data.get("clarity", "clear")),
                structured_request=data.get("structured_request", original),
                follow_up_questions=data.get("follow_up_questions", []),
                identified_scope=data.get("identified_scope", []),
                missing_details=data.get("missing_details", []),
                suggested_constraints=data.get("suggested_constraints", []),
                acceptance_criteria=data.get("acceptance_criteria", []),
            )
        except (ValueError, KeyError):
            # Fallback: treat as clear if parsing fails
            return PromptAnalysis(
                original_prompt=original,
                clarity=ClarityLevel.CLEAR,
                structured_request=original,
            )

    def _format_enhancement(self, data: dict) -> str:
        """Format enhancement data as context for Claude Code."""
        parts = []

        structured = data.get("structured_request", "")
        if structured:
            parts.append(f"[CodeCradle Enhanced Request]\n{structured}")

        scope = data.get("scope", [])
        if scope:
            parts.append(f"Likely affected: {', '.join(scope)}")

        constraints = data.get("constraints", [])
        if constraints:
            parts.append("Constraints:\n" + "\n".join(f"  - {c}" for c in constraints))

        criteria = data.get("acceptance_criteria", [])
        if criteria:
            parts.append("Acceptance criteria:\n" + "\n".join(f"  - {c}" for c in criteria))

        edge_cases = data.get("edge_cases", [])
        if edge_cases:
            parts.append("Edge cases to handle:\n" + "\n".join(f"  - {e}" for e in edge_cases))

        return "\n\n".join(parts)

    def _is_trivial(self, prompt: str) -> bool:
        """Check if a prompt is too simple to warrant analysis."""
        # Very short prompts, single-word commands, or obvious directives
        word_count = len(prompt.split())
        if word_count <= 4:
            return True
        # Slash commands, yes/no, confirmations
        if prompt.strip().startswith("/"):
            return True
        if prompt.strip().lower() in ("yes", "no", "ok", "continue", "go ahead", "looks good"):
            return True
        return False

    def _quick_classify(self, prompt: str) -> PromptType:
        """Fast classification for trivial prompts without API call."""
        lower = prompt.lower()
        if any(w in lower for w in ("fix", "bug", "error", "broken", "crash")):
            return PromptType.BUGFIX
        if any(w in lower for w in ("test", "spec", "coverage")):
            return PromptType.TESTING
        if any(w in lower for w in ("add", "create", "implement", "build", "new")):
            return PromptType.FEATURE
        if any(w in lower for w in ("refactor", "rename", "move", "restructure", "clean")):
            return PromptType.REFACTOR
        if any(w in lower for w in ("what", "how", "why", "explain", "?")):
            return PromptType.QUESTION
        return PromptType.UNKNOWN


def format_clarification_block(analysis: PromptAnalysis) -> str:
    """Format follow-up questions as a user-facing block message."""
    lines = ["[CodeCradle] Your request needs some clarification before I proceed:\n"]

    if analysis.missing_details:
        lines.append("Missing details:")
        for detail in analysis.missing_details:
            lines.append(f"  - {detail}")
        lines.append("")

    if analysis.follow_up_questions:
        lines.append("Questions:")
        for i, q in enumerate(analysis.follow_up_questions, 1):
            lines.append(f"  {i}. {q}")
        lines.append("")

    lines.append("Please provide these details and resubmit, or say 'proceed anyway' to continue with assumptions.")

    return "\n".join(lines)


def format_structured_context(analysis: PromptAnalysis) -> str:
    """Format a clear analysis as additional context for Claude Code."""
    parts = []

    parts.append(f"[CodeCradle Input Enhancement]")
    parts.append(f"Request type: {analysis.prompt_type.value}")

    if analysis.structured_request and analysis.structured_request != analysis.original_prompt:
        parts.append(f"\nStructured request:\n{analysis.structured_request}")

    if analysis.identified_scope:
        parts.append(f"\nIdentified scope: {', '.join(analysis.identified_scope)}")

    if analysis.suggested_constraints:
        parts.append("Constraints to consider:")
        for c in analysis.suggested_constraints:
            parts.append(f"  - {c}")

    if analysis.acceptance_criteria:
        parts.append("Acceptance criteria:")
        for a in analysis.acceptance_criteria:
            parts.append(f"  - {a}")

    return "\n".join(parts)
