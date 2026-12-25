"""Pydantic request and response schemas for YasCareer."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator


def _iso_date(value: str | None) -> str | None:
    if value in (None, ""):
        return value
    date.fromisoformat(value)  # ValueError becomes a 422
    return value


def _iso_datetime(value: str | None) -> str | None:
    if value in (None, ""):
        return value
    datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value


class ProfileUpdate(BaseModel):
    display_name: str | None = None
    headline: str | None = None
    summary: str | None = None
    skills: list[str] | None = None
    languages: list[str] | None = None
    target_roles: list[str] | None = None
    seniority: str | None = None
    remote_rule: str | None = None
    max_travel_percent: int | None = None
    country: str | None = None
    salary_min: int | None = None
    salary_currency: str | None = None
    exclusions: list[str] | None = None


class CVSectionsUpdate(BaseModel):
    headline: str | None = None
    summary: str | None = None
    contact: list[str] | None = None
    skills: list[str] | None = None
    experience: list[str] | None = None
    projects: list[str] | None = None
    education: list[str] | None = None
    certifications: list[str] | None = None
    languages: list[str] | None = None


class CVDesignUpdate(BaseModel):
    layout: str | None = None
    accent_theme: str | None = None
    font_family: str | None = None
    density: str | None = None
    language: str | None = None
    show_photo: bool | None = None
    photo_shape: str | None = None
    photo_data_url: str | None = None
    section_order: list[str] | None = None
    sidebar_sections: list[str] | None = None
    section_icons: dict[str, str] | None = None


class CVTailorRequest(BaseModel):
    application_id: int | None = None
    title: str | None = None


class CVRevisionUpdate(BaseModel):
    title: str | None = None
    tailored_text: str | None = None
    sections: dict[str, Any] | None = None


class PreparePackRequest(BaseModel):
    notes: str = ""
    stage: str = "ready_for_review"


class DismissJobRequest(BaseModel):
    reason: str = "dismissed"
    block_company: bool = False


class AutopilotConfigUpdate(BaseModel):
    enabled: bool | None = None
    interval_hours: int | None = None
    sync_limit: int | None = None
    run_auto_apply: bool | None = None
    eml_watch_dir: str | None = None


class InterviewPrepRequest(BaseModel):
    application_id: int | None = None


class AutoApplyConfigUpdate(BaseModel):
    enabled: bool | None = None
    min_match_score: float | None = None
    min_skill_match_percent: float | None = None
    max_applications_per_run: int | None = None
    require_work_model_match: bool | None = None
    require_language_match: bool | None = None
    require_location_match: bool | None = None
    exclude_keywords: list[str] | None = None
    auto_prepare_tailored_docs: bool | None = None


class AutoApplyRunRequest(BaseModel):
    min_match_score: float | None = None
    min_skill_match_percent: float | None = None
    max_applications_per_run: int | None = None
    require_work_model_match: bool | None = None
    require_language_match: bool | None = None
    require_location_match: bool | None = None
    exclude_keywords: list[str] | None = None


class AutoApplyConfirmRequest(BaseModel):
    confirmed_by_user: bool = False
    confirmation_phrase: str = ""
    item_ids: list[int] | None = None


class SearchProfileCreate(BaseModel):
    name: str
    preset_key: str | None = None
    query: str = ""
    country: str = "DE"
    remote_only: bool = True
    no_travel: bool = True
    languages: list[str] = Field(default_factory=lambda: ["en"])
    min_salary: int | None = None
    weights: dict[str, float] | None = None


class SourceCreate(BaseModel):
    name: str
    adapter_type: str
    config: dict[str, Any] = Field(default_factory=dict)
    rate_limit_seconds: float = 2.0
    enabled: bool = True


class SourceDetect(BaseModel):
    url: str
    add: bool = False
    name: str | None = None


class PresetToggle(BaseModel):
    enabled: bool
    key: str | None = None
    pack: str | None = None


class CountryPackApply(BaseModel):
    country: str = Field(min_length=2, max_length=10)
    include_global: bool = True
    auto_stack: bool = False


class JobAlertImportRequest(BaseModel):
    subject: str = ""
    sender: str = ""
    body: str = Field(min_length=1)
    source_hint: str = ""


class LiveSearchRequest(BaseModel):
    query: str = Field(default="", max_length=100)
    country: str = Field(default="", max_length=60)
    work_model: str = Field(default="", max_length=20)
    limit: int = Field(default=25, ge=1, le=100)


class SourceUpdate(BaseModel):
    name: str | None = None
    config: dict[str, Any] | None = None
    rate_limit_seconds: float | None = None
    enabled: bool | None = None


class SettingsUpdate(BaseModel):
    theme: str | None = None
    dir: str | None = None
    default_sync_limit: int | None = None
    auto_score_on_sync: bool | None = None
    onboarding_dismissed: bool | None = None
    browser_engine: str | None = None
    ai_provider: str | None = None
    ai_model: str | None = None


class UpdatePrefs(BaseModel):
    update_auto_check: bool | None = None
    update_beta_channel: bool | None = None


class UpdateToken(BaseModel):
    token: str | None = Field(default=None, max_length=255)


class UpdateSkip(BaseModel):
    version: str = Field(max_length=64)


class RatingIn(BaseModel):
    stars: int = Field(ge=1, le=5)


class RatingPrompted(BaseModel):
    never: bool = False


class ApplicationCreate(BaseModel):
    job_id: int
    notes: str = ""


class ApplicationUpdate(BaseModel):
    stage: str | None = None
    cv_draft: str | None = None
    cover_letter_draft: str | None = None
    notes: str | None = None
    follow_up_date: str | None = None
    response_notes: str | None = None

    _check_follow_up = field_validator("follow_up_date")(_iso_date)


class ApplicationSubmitRequest(BaseModel):
    confirmed_by_user: bool = False
    confirmation_phrase: str = ""


class InterviewCreate(BaseModel):
    application_id: int
    scheduled_for: str
    interview_type: str = "screening"
    location_or_link: str = ""
    notes: str = ""

    _check_when = field_validator("scheduled_for")(_iso_datetime)


class InterviewUpdate(BaseModel):
    status: str | None = None
    scheduled_for: str | None = None
    notes: str | None = None

    _check_when = field_validator("scheduled_for")(_iso_datetime)


class EmailImportRequest(BaseModel):
    application_id: int | None = None
    subject: str
    sender: str = ""
    body: str
    received_at: str | None = None
