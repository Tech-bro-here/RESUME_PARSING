"""
sheets_service.py  —  v2

FIX: 3.5-MINUTE STARTUP HANG
  googleapiclient.discovery.build('sheets', 'v4', ...) fetches a discovery
  document from Google's servers (HTTP request to googleapis.com) on EVERY
  call. With a slow or cold connection this takes 30-90 seconds.
  The old code called build() twice per pipeline run:
    1. In get_sheets_service() at pipeline startup
    2. Again inside sync_pending_to_sheets() → get_sheets_service()
  Total hang: up to 3.5 minutes before the first IMAP connection is even made.

  Fix: cache the built service object in a module-level variable.
  build() is called only ONCE per process lifetime — subsequent calls return
  the cached object instantly.

FIX: DISCOVERY DOCUMENT CACHE
  Even with object caching, the first build() still fetches the discovery doc.
  Pass cache_discovery=False to skip the on-disk cache file (avoids permission
  errors in some deployment environments) but the network fetch still happens once.
"""

import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent.parent

SHEET_HEADERS = [
    "Candidate Name", "Email ID", "Phone Number", "Location",
    "Qualification", "Year of Pass Out", "Internship Start Date",
    "Internship End Date", "Internship Topic", "Work Experience",
    "Source Email", "Extracted At",
]

# FIX: Module-level cache — build() called only once per process
_sheets_service_cache = None


def get_sheets_service(credentials_file=None, token_file=None):
    """
    Returns a cached Google Sheets service object.
    First call: builds the service (one HTTP request to fetch discovery doc).
    Subsequent calls: returns cached object instantly — no network request.
    """
    global _sheets_service_cache
    if _sheets_service_cache is not None:
        return _sheets_service_cache

    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    sa_file = str(BASE_DIR / 'service_account.json')
    creds = service_account.Credentials.from_service_account_file(
        sa_file, scopes=['https://www.googleapis.com/auth/spreadsheets']
    )
    # cache_discovery=False avoids stale/corrupt cache files in deployment
    _sheets_service_cache = build('sheets', 'v4', credentials=creds,
                                   cache_discovery=False)
    logger.info("Google Sheets service built and cached.")
    return _sheets_service_cache


def ensure_header_row(service, sheet_id: str, sheet_name: str = "Sheet1"):
    try:
        result = service.spreadsheets().values().get(
            spreadsheetId=sheet_id,
            range=f"{sheet_name}!A1:L1"
        ).execute()
        existing = result.get('values', [])
        if not existing or existing[0] != SHEET_HEADERS:
            service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"{sheet_name}!A1",
                valueInputOption='RAW',
                body={'values': [SHEET_HEADERS]}
            ).execute()
            logger.info("Header row created.")
    except Exception as e:
        logger.error(f"ensure_header_row failed: {e}")


def _build_row(candidate) -> list:
    def s(val):
        return '' if val is None else str(val).strip()
    return [
        s(candidate.name),
        s(candidate.email),
        s(candidate.phone),
        s(candidate.location),
        s(candidate.qualification),
        s(candidate.year_of_passout),
        s(candidate.internship_start_date),
        s(candidate.internship_end_date),
        s(candidate.internship_topic),
        s(candidate.work_experience),
        s(candidate.source_email),
        candidate.extracted_at.strftime('%Y-%m-%d %H:%M:%S') if candidate.extracted_at else '',
    ]


def _get_sheet_identifiers(service, sheet_id: str) -> set:
    """Read Sheet and return set of (type, value) identifiers already present."""
    identifiers = set()
    try:
        result = service.spreadsheets().values().get(
            spreadsheetId=sheet_id,
            range="Sheet1!A:C"
        ).execute()
        rows = result.get('values', [])[1:]  # skip header
        for row in rows:
            name  = row[0].strip().lower() if len(row) > 0 and row[0].strip() else ''
            email = row[1].strip().lower() if len(row) > 1 and row[1].strip() else ''
            phone = row[2].strip()         if len(row) > 2 and row[2].strip() else ''
            if email: identifiers.add(('email', email))
            if phone: identifiers.add(('phone', phone))
            if name:  identifiers.add(('name',  name))
    except Exception as e:
        logger.error(f"Failed to read Sheet identifiers: {e}")
    return identifiers


def _is_in_sheet(candidate, sheet_identifiers: set) -> bool:
    if candidate.email and ('email', candidate.email.lower()) in sheet_identifiers:
        return True
    if candidate.phone and ('phone', candidate.phone.strip()) in sheet_identifiers:
        return True
    if candidate.name and ('name', candidate.name.lower()) in sheet_identifiers:
        return True
    return False


def append_candidate_row(service, sheet_id: str, candidate,
                          sheet_name: str = "Sheet1") -> bool:
    """Append a single candidate row. Retries once on SSL/network error."""
    for attempt in range(2):
        try:
            row = _build_row(candidate)
            service.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=f"{sheet_name}!A1",
                valueInputOption='RAW',
                insertDataOption='INSERT_ROWS',
                body={'values': [row]}
            ).execute()
            return True
        except Exception as e:
            err = str(e)
            # FIX: SSL EOF / network drop — invalidate cache and rebuild once
            if ('EOF' in err or 'ssl' in err.lower() or
                    'connection' in err.lower() or 'getaddrinfo' in err.lower()):
                if attempt == 0:
                    logger.warning(f"Sheets SSL/network error — rebuilding connection: {e}")
                    global _sheets_service_cache
                    _sheets_service_cache = None
                    try:
                        service = get_sheets_service()
                    except Exception:
                        pass
                    continue
            logger.error(f"append_candidate_row failed for '{candidate.name}': {e}")
            return False
    return False


def sync_pending_to_sheets(sheet_id: str, status_callback=None) -> dict:
    """
    Reliable sync: reads what is ACTUALLY in the Sheet, compares against
    ALL DB records, and writes any that are missing.
    """
    from resume_app.models import Candidate

    result = {'synced': 0, 'failed': 0}

    if status_callback:
        status_callback("Connecting to Google Sheets...")

    try:
        service = get_sheets_service()
        ensure_header_row(service, sheet_id)
    except Exception as e:
        logger.error(f"Cannot connect to Sheets: {e}")
        if status_callback:
            status_callback(f"❌ Cannot connect to Sheets: {e}")
        return result

    if status_callback:
        status_callback("Reading current Sheet contents...")
    sheet_identifiers = _get_sheet_identifiers(service, sheet_id)
    logger.info(f"Sheet currently has {len(sheet_identifiers)} identifiers")

    all_candidates = list(Candidate.objects.all().order_by('extracted_at'))
    logger.info(f"DB has {len(all_candidates)} total candidates")

    missing = []
    truly_blank = []

    for c in all_candidates:
        has_any_data = any([c.name, c.email, c.phone, c.location, c.qualification])
        if not has_any_data:
            truly_blank.append(c)
            continue
        if _is_in_sheet(c, sheet_identifiers):
            if not c.synced_to_sheet:
                c.synced_to_sheet = True
                c.save(update_fields=['synced_to_sheet'])
        else:
            missing.append(c)

    logger.info(f"Missing from Sheet: {len(missing)}, Truly blank: {len(truly_blank)}")

    for c in truly_blank:
        if not c.synced_to_sheet:
            c.synced_to_sheet = True
            c.save(update_fields=['synced_to_sheet'])

    if not missing:
        if status_callback:
            status_callback("✅ All records are already in Google Sheets!")
        return result

    if status_callback:
        status_callback(f"Writing {len(missing)} missing records to Sheets...")

    chunk_size = 100
    for chunk_start in range(0, len(missing), chunk_size):
        chunk = missing[chunk_start:chunk_start + chunk_size]
        rows  = [_build_row(c) for c in chunk]

        if status_callback:
            status_callback(
                f"Writing rows {chunk_start+1}–{chunk_start+len(chunk)} "
                f"of {len(missing)}..."
            )

        success = False
        for attempt in range(3):
            try:
                service.spreadsheets().values().append(
                    spreadsheetId=sheet_id,
                    range="Sheet1!A1",
                    valueInputOption='RAW',
                    insertDataOption='INSERT_ROWS',
                    body={'values': rows}
                ).execute()
                success = True
                break
            except Exception as e:
                err = str(e)
                if '429' in err or 'quota' in err.lower():
                    wait = 15 * (attempt + 1)
                    logger.warning(f"Rate limit — waiting {wait}s")
                    if status_callback:
                        status_callback(f"Rate limit — waiting {wait}s...")
                    time.sleep(wait)
                elif 'EOF' in err or 'ssl' in err.lower():
                    # FIX: Rebuild service on SSL error
                    logger.warning(f"SSL error on batch write — rebuilding: {e}")
                    global _sheets_service_cache
                    _sheets_service_cache = None
                    try:
                        service = get_sheets_service()
                    except Exception:
                        pass
                    time.sleep(5)
                else:
                    logger.error(f"Batch write error: {e}")
                    break

        if success:
            ids = [c.pk for c in chunk]
            Candidate.objects.filter(pk__in=ids).update(synced_to_sheet=True)
            result['synced'] += len(chunk)
            logger.info(f"Wrote {len(chunk)} rows to Sheet")
        else:
            result['failed'] += len(chunk)
            logger.error(f"Failed to write {len(chunk)} rows")

    if status_callback:
        total_db     = Candidate.objects.count()
        total_synced = Candidate.objects.filter(synced_to_sheet=True).count()
        status_callback(
            f"✅ Sync done! Wrote {result['synced']} rows. "
            f"DB: {total_db} | Sheet: ~{total_synced}"
        )

    return result