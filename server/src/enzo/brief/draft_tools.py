from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from enzo.brief.draft_store import DraftStore
from enzo.connectors.google import GoogleConnectors
from enzo.context import origin_var
from enzo.schedule.recurrence import zone
from enzo.schedule.tools import user_zone
from enzo.tools.registry import Prepared, Tool, tool


class _Enable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: int = Field(default=7, ge=1, le=30, description="Days before drafting turns off.")
    job_id: int | None = None
    subject: str | None = None


class _Disable(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Status(BaseModel):
    text: str


def draft_tools(consent: DraftStore, google: GoogleConnectors) -> list[Tool[Any, Any]]:
    async def pin(p: _Enable) -> Prepared[_Enable]:
        if origin_var.get() != "user":
            raise ValueError("Ask from your own ordinary chat to enable drafts.")
        job_id = await consent.current_job_id()
        if job_id is None:
            raise ValueError("Set a daily brief before enabling drafts.")
        account = google.draft_account()
        if account is None:
            raise ValueError("Connect Gmail with access to read email and create drafts first.")
        subject, email = account
        return Prepared(
            _Enable(days=p.days, job_id=job_id, subject=subject),
            summary=(
                f"With your daily brief, allow Enzo to read unread mail in {email}, use your "
                "connected model to write up to three replies per run, and save them in Gmail "
                "Drafts. Enzo never sends them. This uses model quota and stops "
                f"after {p.days} day{'s' if p.days != 1 else ''} or when you turn drafts off."
            ),
        )

    @tool(
        name="enable_brief_drafts",
        description=(
            "Enable Gmail reply drafts for the existing daily brief when the user explicitly "
            "asks to turn brief drafts on. Asks first. Choose the user's duration if given."
        ),
        requires_approval=True,
        always_asks="starts recurring Gmail draft creation",
        prepare=pin,
    )
    async def enable_brief_drafts(p: _Enable) -> _Status:
        account = google.draft_account()
        if account is None or account[0] != p.subject or p.job_id is None:
            raise ValueError("The brief or Gmail account changed. Ask to enable drafts again.")
        until = datetime.now(UTC) + timedelta(days=p.days)
        if not await consent.set_consent(p.job_id, account[0], until):
            raise ValueError("The daily brief changed. Ask to enable drafts again.")
        ends = until.astimezone(zone(user_zone()))
        return _Status(text=f"Gmail drafts are on until {ends:%b %-d at %-I:%M %p %Z}.")

    @tool(
        name="disable_brief_drafts",
        description=(
            "Turn Gmail reply drafts for the daily brief off when the user asks. "
            "The brief keeps running and existing Gmail drafts stay in place."
        ),
        requires_approval=True,
        always_asks="changes the scheduled Gmail task",
        summary=lambda _: "Turn Gmail reply drafts off and keep your daily brief running.",
    )
    async def disable_brief_drafts(_p: _Disable) -> _Status:
        if origin_var.get() != "user":
            raise ValueError("Ask from your own chat to disable drafts.")
        await consent.disable()
        return _Status(text="Gmail drafts are off. Your daily brief still runs.")

    return [enable_brief_drafts, disable_brief_drafts]
