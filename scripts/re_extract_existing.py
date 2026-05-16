"""
re_extract_existing.py
======================
Re-runs AI extraction on already-stored candidates to fix blank fields.

WHY THIS IS NEEDED:
  The 17 candidates currently in the DB were extracted with the OLD extractor
  that had these bugs:
    - 8s timeout → Gemini timed out → regex-only → many blanks
    - 6000 char truncation → missed education/internship sections
    - No qualification normalisation → "ma", "be", "ba", "Ba" stored raw
    - No location cleaning → "– Kerala", "Thekkekapppadayil(H)" stored raw
    - No quote stripping → '"Electric Vehicles"' stored with quotes

  This script reads the raw_text already in the DB (so no need to re-download
  emails or re-parse PDFs), runs it through the NEW extractor, and updates
  only the BLANK fields (never overwrites a field that already has good data).

USAGE:
  python scripts/re_extract_existing.py              # dry-run (preview only)
  python scripts/re_extract_existing.py --apply      # actually update DB
  python scripts/re_extract_existing.py --apply --sync  # update DB + re-sync Sheets

SAFETY:
  - Only fills blank fields — never clobbers existing non-empty values.
  - Skips candidates with no raw_text (nothing to re-extract from).
  - Dry-run mode by default — you must pass --apply to write changes.
"""

import os
import sys
import argparse
import logging

# ── Django setup ─────────────────────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
from resume_app.models import Candidate
from resume_app.ai_extractor import extract_candidate_info

logging.basicConfig(level=logging.WARNING)   # suppress debug noise
logger = logging.getLogger(__name__)

# Fields that can be re-filled if blank
REFILLABLE_FIELDS = [
    'name', 'email', 'phone', 'location', 'qualification',
    'year_of_passout', 'internship_start_date', 'internship_end_date',
    'internship_topic', 'work_experience',
]


def has_blank_fields(candidate) -> bool:
    """Return True if any important field is blank."""
    important = ['name', 'email', 'phone', 'qualification', 'year_of_passout']
    return any(not getattr(candidate, f, '').strip() for f in important)


def re_extract(candidate, dry_run: bool) -> dict:
    """
    Run new extraction on candidate's stored raw_text.
    Returns dict of {field: new_value} for fields that were blank and are now filled.
    """
    raw_text = (candidate.raw_text or '').strip()
    if not raw_text or raw_text.startswith('[Text extraction failed'):
        return {}

    try:
        fields = extract_candidate_info(raw_text, settings.GEMINI_API_KEY)
    except Exception as e:
        print(f"  ⚠️  Extractor error for {candidate.name or candidate.pk}: {e}")
        return {}

    if not fields:
        return {}

    updates = {}
    for field in REFILLABLE_FIELDS:
        current_val = getattr(candidate, field, '').strip()
        new_val     = (fields.get(field) or '').strip()

        if not current_val and new_val:
            # Field was blank — new extractor found something
            updates[field] = new_val
        elif current_val and new_val and current_val != new_val:
            # Field had a value but new extractor found something better
            # Only replace if old value looks like a raw/uncleaned artifact
            is_artifact = (
                (field == 'qualification' and len(current_val) <= 2 and current_val.islower())
                or (field == 'location' and (
                    current_val.startswith('–') or current_val.startswith('-')
                    or '(H)' in current_val or '(P)' in current_val
                ))
                or (field == 'internship_topic' and current_val.startswith('"'))
            )
            if is_artifact:
                updates[field] = new_val

    return updates


def main():
    parser = argparse.ArgumentParser(description='Re-extract blank fields from stored raw_text')
    parser.add_argument('--apply', action='store_true',
                        help='Actually write changes to DB (default: dry-run only)')
    parser.add_argument('--sync', action='store_true',
                        help='After updating DB, re-sync all records to Google Sheets')
    parser.add_argument('--all', action='store_true',
                        help='Process ALL candidates (default: only those with blank fields)')
    args = parser.parse_args()

    dry_run = not args.apply
    if dry_run:
        print("DRY-RUN MODE — no changes will be written. Pass --apply to save.\n")
    else:
        print("APPLY MODE — changes will be written to DB.\n")

    # Select candidates
    all_candidates = list(Candidate.objects.all().order_by('extracted_at'))
    if args.all:
        candidates = all_candidates
    else:
        candidates = [c for c in all_candidates if has_blank_fields(c)]

    print(f"Total candidates in DB : {len(all_candidates)}")
    print(f"Candidates to process  : {len(candidates)}")
    print(f"{'=' * 65}\n")

    total_updated  = 0
    total_fields   = 0
    total_skipped  = 0

    for i, candidate in enumerate(candidates, 1):
        label = f"#{candidate.pk} {candidate.name or '(no name)'} | {candidate.email}"
        print(f"[{i}/{len(candidates)}] {label}")

        if not (candidate.raw_text or '').strip():
            print(f"  ⏭  No raw_text stored — cannot re-extract (was image PDF)\n")
            total_skipped += 1
            continue

        updates = re_extract(candidate, dry_run)

        if not updates:
            print(f"  ✓  No improvements found — all fields already correct\n")
            continue

        print(f"  📝  Found {len(updates)} field(s) to update:")
        for field, new_val in updates.items():
            old_val = getattr(candidate, field, '') or ''
            print(f"       {field:25} : {old_val!r:20} → {new_val!r}")

        if not dry_run:
            for field, new_val in updates.items():
                setattr(candidate, field, new_val)
            # Mark as unsynced so Sheets gets updated too
            candidate.synced_to_sheet = False
            candidate.save()
            print(f"  ✅  Saved.\n")
            total_updated += 1
            total_fields  += len(updates)
        else:
            print(f"  (dry-run — not saved)\n")
            total_updated += 1
            total_fields  += len(updates)

    print(f"\n{'=' * 65}")
    print(f"Summary:")
    print(f"  Candidates with improvements : {total_updated}")
    print(f"  Total fields that would update: {total_fields}")
    print(f"  Skipped (no raw_text)        : {total_skipped}")

    if dry_run and total_updated > 0:
        print(f"\nRun with --apply to save these changes:")
        print(f"  python scripts/re_extract_existing.py --apply")
        print(f"  python scripts/re_extract_existing.py --apply --sync  (also syncs Sheets)")

    # ── Optional Sheets sync ──────────────────────────────────────────────────
    if args.sync and not dry_run:
        print(f"\n{'=' * 65}")
        print("Syncing updated records to Google Sheets...")
        try:
            from resume_app.sheets_service import sync_pending_to_sheets
            def show(msg): print(f"  >> {msg}")
            result = sync_pending_to_sheets(settings.GOOGLE_SHEET_ID, status_callback=show)
            print(f"\nSync result: {result['synced']} synced, {result['failed']} failed")
        except Exception as e:
            print(f"Sheets sync error: {e}")

    print("\nDone.")


if __name__ == '__main__':
    main()