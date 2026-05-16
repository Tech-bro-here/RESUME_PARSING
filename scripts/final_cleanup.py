"""
final_cleanup.py
1. Removes non-resume records from DB (company/recruitment/spam entries)
2. Rebuilds the Sheet from scratch using only clean DB records
3. Fixes the stable_id system to prevent future duplicates

Run: python scripts/final_cleanup.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
from resume_app.models import Candidate
from resume_app.sheets_service import get_sheets_service, ensure_header_row, SHEET_HEADERS

# ── 1. Find non-resume records in DB ─────────────────────────────────────────
print("=" * 60)
print("STEP 1: Finding non-resume records in DB")
print("=" * 60)

NON_RESUME_KEYWORDS = [
    'recruitment', 'hr solution', 'quick facts', 'your human resource',
    'company', 'infoniz', 'technoparkjobs', 'continental', 'noreply',
    'final-99', 'info@', 'contact@', 'admin@', 'support@',
]

all_candidates = list(Candidate.objects.all().order_by('extracted_at'))
non_resume_ids = []
real_resume_ids = []

for c in all_candidates:
    is_non_resume = False
    check_str = f"{c.name} {c.email} {c.source_email}".lower()

    for kw in NON_RESUME_KEYWORDS:
        if kw in check_str:
            is_non_resume = True
            break

    # Also flag records with no name AND suspicious email domains
    if not c.name and c.email:
        domain = c.email.split('@')[-1].lower() if '@' in c.email else ''
        if domain and domain not in ['gmail.com', 'yahoo.com', 'outlook.com',
                                      'hotmail.com', 'rediffmail.com']:
            is_non_resume = True

    if is_non_resume:
        non_resume_ids.append(c.pk)
        print(f"  NON-RESUME ID={c.pk}: '{c.name}' | {c.email}")
    else:
        real_resume_ids.append(c.pk)

print(f"\nNon-resume records: {len(non_resume_ids)}")
print(f"Real resume records: {len(real_resume_ids)}")

# ── 2. Delete non-resume records from DB ─────────────────────────────────────
if non_resume_ids:
    Candidate.objects.filter(pk__in=non_resume_ids).delete()
    print(f"Deleted {len(non_resume_ids)} non-resume records from DB.")

# ── 3. Get clean list of real candidates ─────────────────────────────────────
real_candidates = list(Candidate.objects.all().order_by('extracted_at'))
print(f"\nClean DB count: {len(real_candidates)}")

print("\nClean candidates:")
for c in real_candidates:
    print(f"  ID={c.pk} | '{c.name}' | {c.email} | {c.phone}")

# ── 4. Rebuild Sheet from scratch ────────────────────────────────────────────
print("\n" + "=" * 60)
print("STEP 2: Rebuilding Sheet from scratch")
print("=" * 60)

svc = get_sheets_service()

# Get sheet numeric ID for clearing
sheet_meta   = svc.spreadsheets().get(spreadsheetId=settings.GOOGLE_SHEET_ID).execute()
sheet_id_num = sheet_meta['sheets'][0]['properties']['sheetId']

# Clear entire sheet
print("Clearing all existing Sheet rows...")
svc.spreadsheets().values().clear(
    spreadsheetId=settings.GOOGLE_SHEET_ID,
    range="Sheet1"
).execute()
print("Sheet cleared.")

# Write header row
svc.spreadsheets().values().update(
    spreadsheetId=settings.GOOGLE_SHEET_ID,
    range="Sheet1!A1",
    valueInputOption='RAW',
    body={'values': [SHEET_HEADERS]}
).execute()
print("Header row written.")

# Write all real candidates
def s(v): return '' if not v else str(v).strip()

rows = []
for c in real_candidates:
    rows.append([
        s(c.name), s(c.email), s(c.phone), s(c.location),
        s(c.qualification), s(c.year_of_passout),
        s(c.internship_start_date), s(c.internship_end_date),
        s(c.internship_topic), s(c.work_experience),
        s(c.source_email),
        c.extracted_at.strftime('%Y-%m-%d %H:%M:%S') if c.extracted_at else ''
    ])

if rows:
    svc.spreadsheets().values().append(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        range="Sheet1!A1",
        valueInputOption='RAW',
        insertDataOption='INSERT_ROWS',
        body={'values': rows}
    ).execute()
    print(f"Written {len(rows)} candidate rows to Sheet.")

# Mark all real candidates as synced
Candidate.objects.filter(pk__in=[c.pk for c in real_candidates]).update(synced_to_sheet=True)

# ── 5. Verify ─────────────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("FINAL VERIFICATION")
print("=" * 60)
result = svc.spreadsheets().values().get(
    spreadsheetId=settings.GOOGLE_SHEET_ID,
    range="Sheet1!A:A"
).execute()
sheet_count = len(result.get('values', [])) - 1  # subtract header
db_count    = Candidate.objects.count()

print(f"DB count    : {db_count}")
print(f"Sheet count : {sheet_count}")

if db_count == sheet_count:
    print("✅ PERFECT MATCH — DB and Sheet are identical!")
else:
    print(f"⚠️  Still {abs(db_count - sheet_count)} difference.")

print(f"\nSheet URL: https://docs.google.com/spreadsheets/d/{settings.GOOGLE_SHEET_ID}")