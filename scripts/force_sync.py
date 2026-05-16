"""
force_sync.py
Ignores the synced_to_sheet flag completely.
Reads ALL DB records, reads ALL Sheet rows, finds what's missing, writes it.
Run: python scripts/force_sync.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
from resume_app.models import Candidate
from resume_app.sheets_service import get_sheets_service

svc = get_sheets_service()

# ── Read ALL current Sheet rows ───────────────────────────────────────────────
result = svc.spreadsheets().values().get(
    spreadsheetId=settings.GOOGLE_SHEET_ID,
    range="Sheet1!A:L"
).execute()
sheet_rows = result.get('values', [])[1:]  # skip header
print(f"Sheet currently has: {len(sheet_rows)} data rows")

# Build identifiers from Sheet (email + phone + name)
sheet_ids = set()
for row in sheet_rows:
    if len(row) > 0 and row[0].strip(): sheet_ids.add(('name',  row[0].strip().lower()))
    if len(row) > 1 and row[1].strip(): sheet_ids.add(('email', row[1].strip().lower()))
    if len(row) > 2 and row[2].strip(): sheet_ids.add(('phone', row[2].strip()))

# ── Find DB records missing from Sheet ───────────────────────────────────────
all_candidates = list(Candidate.objects.all().order_by('extracted_at'))
print(f"DB has: {len(all_candidates)} records")

missing = []
for c in all_candidates:
    in_sheet = False
    if c.email and ('email', c.email.lower()) in sheet_ids: in_sheet = True
    if c.phone and ('phone', c.phone.strip())  in sheet_ids: in_sheet = True
    if c.name  and ('name',  c.name.lower())   in sheet_ids: in_sheet = True
    if not in_sheet:
        missing.append(c)

print(f"Missing from Sheet: {len(missing)}")
for c in missing:
    print(f"  ID={c.pk} | '{c.name}' | {c.email} | {c.phone}")

if not missing:
    print("✅ All records already in Sheet!")
    sys.exit(0)

# ── Write missing rows ────────────────────────────────────────────────────────
def s(v): return '' if not v else str(v).strip()

rows = []
for c in missing:
    rows.append([
        s(c.name), s(c.email), s(c.phone), s(c.location),
        s(c.qualification), s(c.year_of_passout),
        s(c.internship_start_date), s(c.internship_end_date),
        s(c.internship_topic), s(c.work_experience),
        s(c.source_email),
        c.extracted_at.strftime('%Y-%m-%d %H:%M:%S') if c.extracted_at else ''
    ])

print(f"\nWriting {len(rows)} rows to Sheet...")
try:
    svc.spreadsheets().values().append(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        range="Sheet1!A1",
        valueInputOption='RAW',
        insertDataOption='INSERT_ROWS',
        body={'values': rows}
    ).execute()

    # Update flag for written records
    ids = [c.pk for c in missing]
    Candidate.objects.filter(pk__in=ids).update(synced_to_sheet=True)
    print(f"✅ Successfully wrote {len(rows)} rows!")

except Exception as e:
    print(f"❌ Write failed: {e}")
    import traceback; traceback.print_exc()
    sys.exit(1)

# ── Verify ────────────────────────────────────────────────────────────────────
result2 = svc.spreadsheets().values().get(
    spreadsheetId=settings.GOOGLE_SHEET_ID,
    range="Sheet1!A:A"
).execute()
sheet_count = len(result2.get('values', [])) - 1
db_count    = Candidate.objects.count()
print(f"\nFinal — DB: {db_count} | Sheet: {sheet_count}")
if db_count == sheet_count:
    print("✅ DB and Sheet match perfectly!")
else:
    print(f"⚠️  Still {abs(db_count - sheet_count)} difference.")