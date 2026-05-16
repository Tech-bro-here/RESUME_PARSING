"""
cleanup_blank.py
Removes completely blank candidate records from the database
and cleans up the 7 blank rows just written to Sheet.

Run: python scripts/cleanup_blank.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
from resume_app.models import Candidate
from resume_app.sheets_service import get_sheets_service

# ── 1. Find and delete blank DB records ──────────────────────────────────────
blank = Candidate.objects.filter(
    name='', email='', phone='', location='', qualification=''
)
blank_count = blank.count()
print(f"Blank records in DB: {blank_count}")

if blank_count > 0:
    blank.delete()
    print(f"Deleted {blank_count} blank records from DB.")

print(f"DB records remaining: {Candidate.objects.count()}")

# ── 2. Clean blank rows from Sheet ───────────────────────────────────────────
print("\nCleaning blank rows from Sheet...")
try:
    svc = get_sheets_service()

    result = svc.spreadsheets().values().get(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        range="Sheet1!A:L"
    ).execute()

    all_rows = result.get('values', [])
    header   = all_rows[0] if all_rows else []
    data_rows = all_rows[1:]

    print(f"Total rows in Sheet (with header): {len(all_rows)}")

    # Find blank row indices (0-based index in data_rows)
    blank_row_indices = []
    for i, row in enumerate(data_rows):
        name  = row[0].strip() if len(row) > 0 else ''
        email = row[1].strip() if len(row) > 1 else ''
        phone = row[2].strip() if len(row) > 2 else ''
        loc   = row[3].strip() if len(row) > 3 else ''
        qual  = row[4].strip() if len(row) > 4 else ''
        if not any([name, email, phone, loc, qual]):
            blank_row_indices.append(i + 1)  # +1 for header row (0-based sheet index)

    print(f"Blank rows found in Sheet: {len(blank_row_indices)}")

    if blank_row_indices:
        # Get sheet ID number for batchUpdate
        sheet_meta   = svc.spreadsheets().get(spreadsheetId=settings.GOOGLE_SHEET_ID).execute()
        sheet_id_num = sheet_meta['sheets'][0]['properties']['sheetId']

        # Delete from bottom to top so indices don't shift
        requests = []
        for row_idx in sorted(blank_row_indices, reverse=True):
            requests.append({
                'deleteDimension': {
                    'range': {
                        'sheetId':    sheet_id_num,
                        'dimension':  'ROWS',
                        'startIndex': row_idx,
                        'endIndex':   row_idx + 1
                    }
                }
            })

        svc.spreadsheets().batchUpdate(
            spreadsheetId=settings.GOOGLE_SHEET_ID,
            body={'requests': requests}
        ).execute()
        print(f"Deleted {len(blank_row_indices)} blank rows from Sheet.")

    # Final count
    final = svc.spreadsheets().values().get(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        range="Sheet1!A:A"
    ).execute()
    final_rows = len(final.get('values', [])) - 1
    print(f"\nFinal Sheet row count: {final_rows}")
    print(f"Final DB count: {Candidate.objects.count()}")

    if Candidate.objects.count() == final_rows:
        print("✅ DB and Sheet are now in sync!")
    else:
        diff = Candidate.objects.count() - final_rows
        print(f"⚠️  Still {diff} difference — run sync again if needed.")

except Exception as e:
    print(f"Sheet cleanup error: {e}")
    import traceback
    traceback.print_exc()