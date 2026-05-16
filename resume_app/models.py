from django.db import models


class Candidate(models.Model):
    """Stores all extracted candidate information from resumes."""

    # Core identity
    name           = models.CharField(max_length=255, blank=True)
    email          = models.EmailField(blank=True)
    phone          = models.CharField(max_length=50, blank=True)
    location       = models.CharField(max_length=255, blank=True)

    # Education
    qualification  = models.CharField(max_length=255, blank=True)
    year_of_passout = models.CharField(max_length=10, blank=True)

    # Internship
    internship_start_date = models.CharField(max_length=50, blank=True)
    internship_end_date   = models.CharField(max_length=50, blank=True)
    internship_topic      = models.CharField(max_length=500, blank=True)

    # Experience
    work_experience = models.TextField(blank=True)

    # Meta
    resume_file     = models.FileField(upload_to='resumes/', blank=True)
    source_email    = models.EmailField(blank=True)

    # stable_id: MD5 hash of sender+filename+date — never changes even if inbox reorganised
    # This is how we track what has already been processed to avoid re-parsing
    gmail_message_id = models.CharField(
        max_length=255, unique=True, blank=True, null=True,
        help_text="Stable ID: MD5(sender+filename+date)"
    )

    extracted_at    = models.DateTimeField(auto_now_add=True)
    synced_to_sheet = models.BooleanField(default=False)
    raw_text        = models.TextField(blank=True)

    class Meta:
        ordering = ['-extracted_at']
        verbose_name = "Candidate"
        verbose_name_plural = "Candidates"

    def __str__(self):
        return f"{self.name} ({self.email})"
