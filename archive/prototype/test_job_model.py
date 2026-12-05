
from job_agent.discovery.models import Job

job = Job(
    title="AI Engineer",
    company="Example Technologies",
    location="Bengaluru, India",
    job_type="Full-time",
    experience_level="Fresher",
    description="Develop AI-powered applications.",
    required_skills=["Python", "Machine Learning", "PyTorch"],
    source="Company Career Page",
    job_url="https://example.com/careers/ai-engineer",
    salary="8-12 LPA",
    is_fresher_friendly=True
)

print(job.model_dump())
