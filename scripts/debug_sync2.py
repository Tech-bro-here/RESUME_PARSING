"""
debug_sync2.py - Find exactly which 25 DB records are missing from Sheets.
Compares DB emails against Sheet emails to find the gap.
Run: python scripts/debug_sync2.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
from resume_app.models import Candidate
from resume_app.sheets_service import get_sheets_service

# Get all DB candidates
db_candidates = list(Candidate.objects.all().order_by('extracted_at'))
print(f"DB total: {len(db_candidates)}")

# Get all rows from Sheet
svc = get_sheets_service()
result = svc.spreadsheets().values().get(
    spreadsheetId=settings.GOOGLE_SHEET_ID,
    range="Sheet1!A:L"
).execute()
sheet_rows = result.get('values', [])[1:]  # skip header
print(f"Sheet rows: {len(sheet_rows)}")
print(f"Missing: {len(db_candidates) - len(sheet_rows)}")

# Build set of sheet emails+names for comparison
sheet_identifiers = set()
for row in sheet_rows:
    name  = row[0].strip().lower() if len(row) > 0 else ''
    email = row[1].strip().lower() if len(row) > 1 else ''
    phone = row[2].strip()         if len(row) > 2 else ''
    if email:
        sheet_identifiers.add(('email', email))
    if name:
        sheet_identifiers.add(('name', name))
    if phone:
        sheet_identifiers.add(('phone', phone))

print("\nCandidates in DB but NOT in Sheet:")
missing = []
for c in db_candidates:
    in_sheet = (
        ('email', c.email.lower()) in sheet_identifiers if c.email else False or
        ('name',  c.name.lower())  in sheet_identifiers if c.name  else False or
        ('phone', c.phone)         in sheet_identifiers if c.phone else False
    )
    if not in_sheet:
        missing.append(c)
        print(f"  ID={c.pk} | '{c.name}' | {c.email} | {c.phone} | synced={c.synced_to_sheet}")

print(f"\nTotal missing from sheet: {len(missing)}")

# Now force-write the missing ones
if missing:
    print(f"\nForce-writing {len(missing)} missing rows to Sheet...")
    rows_to_write = []
    for c in missing:
        def s(v): return '' if not v else str(v).strip()
        rows_to_write.append([
            s(c.name), s(c.email), s(c.phone), s(c.location),
            s(c.qualification), s(c.year_of_passout),
            s(c.internship_start_date), s(c.internship_end_date),
            s(c.internship_topic), s(c.work_experience),
            s(c.source_email),
            c.extracted_at.strftime('%Y-%m-%d %H:%M:%S') if c.extracted_at else ''
        ])

    try:
        svc.spreadsheets().values().append(
            spreadsheetId=settings.GOOGLE_SHEET_ID,
            range="Sheet1!A1",
            valueInputOption='RAW',
            insertDataOption='INSERT_ROWS',
            body={'values': rows_to_write}
        ).execute()
        print(f"SUCCESS — wrote {len(rows_to_write)} missing rows to Sheet!")

        # Verify
        result2 = svc.spreadsheets().values().get(
            spreadsheetId=settings.GOOGLE_SHEET_ID,
            range="Sheet1!A:A"
        ).execute()
        print(f"Sheet now has {len(result2.get('values',[]))-1} data rows")

    except Exception as e:
        print(f"FAILED: {e}")
        import traceback
        traceback.print_exc()