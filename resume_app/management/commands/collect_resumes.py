"""
Management command: python manage.py collect_resumes

Runs the full resume collection pipeline once.
Schedule this with cron or a task scheduler for continuous monitoring.

Example cron (every 5 minutes):
    */5 * * * * cd /path/to/project && python manage.py collect_resumes >> /var/log/resume_collector.log 2>&1
"""

import time
import logging

from django.core.management.base import BaseCommand
from django.conf import settings

from resume_app.pipeline import run_pipeline

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Collect resumes from Gmail and extract candidate data to Google Sheets'

    def add_arguments(self, parser):
        parser.add_argument(
            '--loop',
            action='store_true',
            help='Run continuously in a loop (uses GMAIL_POLL_INTERVAL from settings)',
        )
        parser.add_argument(
            '--interval',
            type=int,
            default=None,
            help='Poll interval in seconds (overrides settings.GMAIL_POLL_INTERVAL)',
        )

    def handle(self, *args, **options):
        interval = options['interval'] or getattr(settings, 'GMAIL_POLL_INTERVAL', 60)

        if options['loop']:
            self.stdout.write(self.style.SUCCESS(
                f'Starting resume collector in loop mode (interval: {interval}s). Press Ctrl+C to stop.'
            ))
            while True:
                self._run_once()
                self.stdout.write(f'Sleeping {interval} seconds...')
                time.sleep(interval)
        else:
            self._run_once()

    def _run_once(self):
        self.stdout.write('Running pipeline...')
        summary = run_pipeline()
        self.stdout.write(self.style.SUCCESS(
            f"Done. Processed: {summary['processed']}, "
            f"New candidates: {summary['new_candidates']}, "
            f"Errors: {len(summary['errors'])}"
        ))
        if summary['errors']:
            for err in summary['errors']:
                self.stdout.write(self.style.ERROR(f"  ERROR: {err}"))
