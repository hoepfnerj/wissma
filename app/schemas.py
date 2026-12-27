"""Request bodies (pydantic) and input normalisation."""

from collections.abc import Callable
from datetime import date

from fastapi import HTTPException
from pydantic import BaseModel, Field


class DeviceAuth(BaseModel):
    id: str = Field(max_length=64)
    secret: str = Field(max_length=128)


class JoinIn(BaseModel):
    """Join a course. Without id/secret the iPad has no identity yet: the server
    creates it (nickname + icon) only now, when the code turns out to be valid."""
    id: str | None = Field(default=None, max_length=64)
    secret: str | None = Field(default=None, max_length=128)
    code: str = Field(max_length=16)


class ClaimIn(BaseModel):
    code: str = Field(max_length=32)
    label: str = Field(default="", max_length=100)


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)

    def clean_name(self, tr: Callable[[str], str]) -> str:
        name = self.name.strip()
        if not name:
            raise HTTPException(422, tr("err.name_missing"))
        return name


class TeacherIn(NameIn):
    school_id: int


class SchoolIn(BaseModel):
    """Creating needs a name (the language defaults to the installation's);
    updating may send only what changes."""
    name: str | None = Field(default=None, max_length=100)
    language: str | None = Field(default=None, max_length=8)
    # Default end date for new courses (only day and month count); "" or null removes it. Only changed when sent.
    year_end: str | None = Field(default=None, pattern=r"^(\d{4}-\d{2}-\d{2})?$")


class CourseIn(BaseModel):
    name: str = Field(default="", max_length=100)
    subject: str = Field(default="", max_length=60)      # Fach, e.g. "Englisch"
    class_name: str = Field(default="", max_length=20)   # Klasse, e.g. "7c"
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")  # the day after it the course is deleted

    def clean(self, tr: Callable[[str], str]) -> tuple[str, str, str, str]:
        try:
            end = date.fromisoformat(self.end_date)
        except ValueError:
            raise HTTPException(422, tr("err.course_end")) from None
        if end < date.today():
            raise HTTPException(422, tr("err.course_end_past"))
        subject, klass = self.subject.strip(), self.class_name.strip()
        name = self.name.strip() or f"{subject} {klass}".strip()
        if not name:
            raise HTTPException(422, tr("err.course_name"))
        return name, subject, klass, self.end_date


class SetIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    questions: list = Field(default_factory=list, max_length=300)
    course_id: int | None = None
    lesson_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def clean_questions(raw: list) -> list[dict]:
    """Normalise a question list from the editor. Incomplete questions are
    kept (drafts); they are validated strictly when a round is started."""
    out = []
    for q in raw:
        if not isinstance(q, dict):
            continue
        options = q.get("options") if isinstance(q.get("options"), list) else []
        options = [str(o or "")[:500] for o in options[:6]]
        correct = q.get("correct")
        if not isinstance(correct, int) or isinstance(correct, bool) \
                or not 0 <= correct < max(len(options), 1):
            correct = 0
        out.append({"text": str(q.get("text") or "")[:2000], "options": options,
                    "correct": correct, "explanation": str(q.get("explanation") or "")[:3000]})
    return out


class CopyIn(BaseModel):
    course_id: int | None = None
    lesson_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class RestoreIn(BaseModel):
    code: str = Field(max_length=32)


class DeleteStudentsIn(BaseModel):
    ids: list[str] = Field(max_length=2000)


class GenerateIn(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    count: int = Field(default=5, ge=1, le=30)
    extra: str = Field(default="", max_length=1000)
    course_id: int | None = None  # subject and grade come from the course
