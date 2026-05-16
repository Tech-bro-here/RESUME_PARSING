"""
Removes blank/empty candidate rows from the database.
Run: python manage.py cleanup_blank
"""
from django.core.management.base import BaseCommand
from resume_app.models import Candidate


class Command(BaseCommand):
    help = 'Remove blank candidate rows from database'

    def handle(self, *args, **options):
        # Find candidates with no name AND no email AND no phone
        blank = Candidate.objects.filter(name='', email='', phone='')
        count = blank.count()
        blank.delete()
        self.stdout.write(self.style.SUCCESS(f'Deleted {count} blank candidate rows.'))
        self.stdout.write('Note: Also manually delete blank rows in your Google Sheet.')
