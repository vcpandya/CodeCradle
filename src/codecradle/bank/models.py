"""Best Practice data models — the schema for every practice in the bank."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class PracticeCategory(str, Enum):
    PERFORMANCE = "performance"
    API_DESIGN = "api_design"
    UI_UX = "ui_ux"
    SECURITY = "security"
    SCALABILITY = "scalability"
    CODE_STRUCTURE = "code_structure"
    TESTING = "testing"
    OPERATIONAL = "operational"
    DATA = "data"
    REUSABILITY = "reusability"


class PracticeSourceType(str, Enum):
    CURATED = "curated"          # Manually imported from URL, doc, or user input
    GENERATED = "generated"      # Auto-generated from codebase analysis or LLM
    COMMUNITY = "community"      # Synced from global best practices repo
    LEARNED = "learned"          # Extracted from journey outcomes (P5)


class PracticeSeverity(str, Enum):
    CRITICAL = "critical"        # Must follow — security, data loss prevention
    RECOMMENDED = "recommended"  # Should follow — significant impact
    SUGGESTED = "suggested"      # Nice to have — minor improvement


class Practice(BaseModel):
    """A single best practice entry in the bank."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    category: PracticeCategory
    subcategory: str = Field(default="", description="e.g., 'api-search', 'auth-jwt'")
    title: str = Field(description="Short descriptive title")
    practice: str = Field(description="The actual recommendation — what to do")
    why: str = Field(description="Reasoning — why this matters")
    example: str = Field(default="", description="Code snippet or concrete example")
    anti_pattern: str = Field(default="", description="What NOT to do")

    # Context matching
    context_triggers: list[str] = Field(
        default_factory=list,
        description="Keywords/phrases that trigger this practice (e.g., 'search API', 'typeahead')",
    )
    applicable_stacks: list[str] = Field(
        default_factory=list,
        description="Tech stacks this applies to (e.g., 'react', 'fastapi', 'postgres')",
    )

    # Provenance
    source_type: PracticeSourceType = PracticeSourceType.CURATED
    source_url: str = Field(default="", description="Original source URL if imported")
    source_description: str = Field(default="", description="Where this came from")

    # Metadata
    severity: PracticeSeverity = PracticeSeverity.RECOMMENDED
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Effectiveness tracking (updated by Learning Engine - P5)
    applied_count: int = Field(default=0, description="Times this practice was injected")
    success_count: int = Field(default=0, description="Times the outcome was successful")
    failure_count: int = Field(default=0, description="Times the outcome was a failure")
    confidence: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Confidence score based on success rate and application count",
    )

    # Preventive linkage (from P5 Learning Engine)
    related_failure_ids: list[str] = Field(
        default_factory=list,
        description="Journey IDs where ignoring this practice caused failure",
    )
    prevents: list[str] = Field(
        default_factory=list,
        description="Failure pattern IDs this practice prevents",
    )

    @property
    def success_rate(self) -> float:
        total = self.success_count + self.failure_count
        if total == 0:
            return 0.0
        return self.success_count / total

    def update_confidence(self) -> None:
        """Recalculate confidence based on application history."""
        if self.applied_count == 0:
            self.confidence = 0.5
            return

        rate = self.success_rate
        # Weight by sample size — more applications = more confident in the rate
        sample_weight = min(self.applied_count / 20, 1.0)  # Full weight at 20+ applications
        self.confidence = 0.5 + (rate - 0.5) * sample_weight
        self.updated_at = datetime.now(timezone.utc)


class PreventiveWarning(BaseModel):
    """Generated when a user request matches a known failure pattern."""

    practice: Practice
    matched_triggers: list[str] = Field(description="Which triggers matched the user's request")
    relevance_score: float = Field(ge=0.0, le=1.0)
    related_failure_summary: str = Field(
        default="",
        description="Brief summary of past failures this practice could prevent",
    )
