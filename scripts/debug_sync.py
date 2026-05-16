"""
debug_sync.py - Shows exactly what happens during sync.
Run: python scripts/debug_sync.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
from resume_app.models import Candidate

print("=" * 60)
print("DATABASE STATUS")
print("=" * 60)
total      = Candidate.objects.count()
synced     = Candidate.objects.filter(synced_to_sheet=True).count()
unsynced   = Candidate.objects.filter(synced_to_sheet=False).count()

print(f"Total in DB        : {total}")
print(f"synced_to_sheet=True  : {synced}")
print(f"synced_to_sheet=False : {unsynced}")

print("\nUnsynced candidates:")
for c in Candidate.objects.filter(synced_to_sheet=False):
    print(f"  ID={c.pk} | name='{c.name}' | email='{c.email}' | phone='{c.phone}'")

print("\n" + "=" * 60)
print("TESTING SHEETS CONNECTION")
print("=" * 60)
try:
    from resume_app.sheets_service import get_sheets_service, ensure_header_row
    svc = get_sheets_service()
    ensure_header_row(svc, settings.GOOGLE_SHEET_ID)
    print("Sheets connection: OK")

    # Count existing rows in sheet
    result = svc.spreadsheets().values().get(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        range="Sheet1!A:A"
    ).execute()
    rows = result.get('values', [])
    print(f"Rows currently in Sheet (including header): {len(rows)}")
    print(f"Actual data rows in Sheet: {len(rows)-1}")

except Exception as e:
    print(f"Sheets error: {e}")

print("\n" + "=" * 60)
print("TESTING BATCH WRITE (1 test row)")
print("=" * 60)
try:
    test_row = ["TEST_NAME","test@test.com","1234567890","TestCity",
                "BTech","2023","","","","","","2026-01-01 00:00:00"]
    resp = svc.spreadsheets().values().append(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        range="Sheet1!A1",
        valueInputOption='RAW',
        insertDataOption='INSERT_ROWS',
        body={'values': [test_row]}
    ).execute()
    print(f"Test row write: SUCCESS")
    print(f"Updated range: {resp.get('updates', {}).get('updatedRange', 'unknown')}")

    # Now delete the test row
    sheet_meta = svc.spreadsheets().get(spreadsheetId=settings.GOOGLE_SHEET_ID).execute()
    sheet_id_num = sheet_meta['sheets'][0]['properties']['sheetId']
    svc.spreadsheets().batchUpdate(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        body={'requests': [{
            'deleteDimension': {
                'range': {
                    'sheetId': sheet_id_num,
                    'dimension': 'ROWS',
                    'startIndex': len(rows),
                    'endIndex': len(rows) + 1
                }
            }
        }]}
    ).execute()
    print("Test row deleted.")

except Exception as e:
    print(f"Test write FAILED: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("NOW RUNNING FULL SYNC")
print("=" * 60)
try:
    from resume_app.sheets_service import sync_pending_to_sheets
    def show(msg):
        print(f"  >> {msg}")
    result = sync_pending_to_sheets(settings.GOOGLE_SHEET_ID, status_callback=show)
    print(f"\nSync result: synced={result['synced']}, failed={result['failed']}")

    # Final check
    synced_after = Candidate.objects.filter(synced_to_sheet=True).count()
    unsynced_after = Candidate.objects.filter(synced_to_sheet=False).count()
    print(f"\nAfter sync - synced_to_sheet=True: {synced_after}")
    print(f"After sync - synced_to_sheet=False: {unsynced_after}")

    result2 = svc.spreadsheets().values().get(
        spreadsheetId=settings.GOOGLE_SHEET_ID,
        range="Sheet1!A:A"
    ).execute()
    rows2 = result2.get('values', [])
    print(f"Rows in Sheet now (including header): {len(rows2)}")
    print(f"Actual data rows in Sheet: {len(rows2)-1}")

except Exception as e:
    print(f"Sync error: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)