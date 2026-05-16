"""
check_duplicates.py — Find ALL duplicates and mismatches between DB and Sheet.
Run: python scripts/check_duplicates.py
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
from resume_app.models import Candidate
from resume_app.sheets_service import get_sheets_service
from collections import defaultdict

# ── 1. Find duplicates in DB ──────────────────────────────────────────────────
print("=" * 60)
print("DUPLICATES IN DATABASE")
print("=" * 60)

all_candidates = list(Candidate.objects.all().order_by('extracted_at'))

# Group by email
email_groups = defaultdict(list)
phone_groups = defaultdict(list)
name_groups  = defaultdict(list)

for c in all_candidates:
    if c.email: email_groups[c.email.lower()].append(c)
    if c.phone: phone_groups[c.phone.strip()].append(c)
    if c.name:  name_groups[c.name.lower()].append(c)

dup_count = 0
dup_ids_to_delete = []

print("\nDuplicate emails:")
for email, candidates in email_groups.items():
    if len(candidates) > 1:
        print(f"  '{email}' appears {len(candidates)} times:")
        for c in candidates:
            print(f"    ID={c.pk} name='{c.name}' extracted={c.extracted_at.strftime('%Y-%m-%d %H:%M')}")
        # Keep the most recent, mark others for deletion
        keep = max(candidates, key=lambda x: x.extracted_at)
        for c in candidates:
            if c.pk != keep.pk:
                dup_ids_to_delete.append(c.pk)
        dup_count += len(candidates) - 1

print(f"\nDuplicate phones:")
for phone, candidates in phone_groups.items():
    if len(candidates) > 1:
        already_counted = all(c.pk in dup_ids_to_delete for c in candidates[:-1])
        if not already_counted:
            print(f"  '{phone}' appears {len(candidates)} times:")
            for c in candidates:
                print(f"    ID={c.pk} name='{c.name}' email='{c.email}'")

print(f"\nTotal duplicate records to remove: {len(set(dup_ids_to_delete))}")
print(f"DB records after cleanup would be: {len(all_candidates) - len(set(dup_ids_to_delete))}")

# ── 2. Show ALL DB records vs Sheet ──────────────────────────────────────────
print("\n" + "=" * 60)
print("ALL DB RECORDS")
print("=" * 60)
for c in all_candidates:
    print(f"ID={c.pk:3} | {c.name[:20]:20} | {c.email[:30]:30} | {c.phone:15} | synced={c.synced_to_sheet}")

# ── 3. Show Sheet rows ────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("ALL SHEET ROWS")
print("=" * 60)
svc = get_sheets_service()
result = svc.spreadsheets().values().get(
    spreadsheetId=settings.GOOGLE_SHEET_ID,
    range="Sheet1!A:C"
).execute()
sheet_rows = result.get('values', [])[1:]
for i, row in enumerate(sheet_rows, 1):
    name  = row[0] if len(row) > 0 else ''
    email = row[1] if len(row) > 1 else ''
    phone = row[2] if len(row) > 2 else ''
    print(f"Row {i:3} | {name[:20]:20} | {email[:30]:30} | {phone}")

# ── 4. Delete duplicates ──────────────────────────────────────────────────────
if dup_ids_to_delete:
    print("\n" + "=" * 60)
    confirm = input(f"Delete {len(set(dup_ids_to_delete))} duplicate DB records? (yes/no): ")
    if confirm.strip().lower() == 'yes':
        deleted = Candidate.objects.filter(pk__in=dup_ids_to_delete).delete()
        print(f"Deleted {deleted[0]} duplicate records.")
        print(f"DB records now: {Candidate.objects.count()}")
    else:
        print("Skipped deletion.")