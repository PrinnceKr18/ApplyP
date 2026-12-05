
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class Job(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=2)
    company: str = Field(min_length=1)

    location: str = "India"
    job_type: Optional[str] = None
    experience_level: Optional[str] = None

    description: str = ""
    required_skills: list[str] = Field(default_factory=list)

    source: str
    job_url: HttpUrl

    salary: Optional[str] = None
    posted_date: Optional[datetime] = None

    is_fresher_friendly: bool = False
