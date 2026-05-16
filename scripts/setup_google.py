"""
setup_google.py — Tests all connections before running the collector.
Usage: python scripts/setup_google.py
"""

import os, sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()
from django.conf import settings

BASE_DIR = Path(__file__).resolve().parent.parent


def test_imap():
    print("\n[1] Testing IMAP Webmail...")
    try:
        from resume_app.gmail_service import get_imap_connection
        mail = get_imap_connection(
            host=settings.IMAP_HOST,
            email_address=settings.IMAP_EMAIL,
            password=settings.IMAP_PASSWORD,
            port=settings.IMAP_PORT,
            use_ssl=settings.IMAP_USE_SSL,
        )
        mail.select("INBOX")
        _, messages = mail.search(None, 'ALL')
        total = len(messages[0].split()) if messages[0] else 0
        mail.logout()
        print(f"✅  Connected! Inbox: {settings.IMAP_EMAIL} ({total} emails)")
        return True
    except Exception as e:
        print(f"❌  IMAP failed: {e}")
        return False


def test_gemini():
    print("\n[2] Testing Gemini AI...")
    if not settings.GEMINI_API_KEY or settings.GEMINI_API_KEY == 'YOUR_GEMINI_API_KEY_HERE':
        print("❌  GEMINI_API_KEY not set in settings.py")
        return False
    models_to_try = [
        "gemini-2.5-flash",
        "gemini-2.0-flash-lite",
        "gemini-2.0-flash",
    ]
    try:
        from google import genai
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        try:
            available = [m.name for m in client.models.list()]
            flash_models = [m for m in available if 'flash' in m.lower() or 'pro' in m.lower()]
            print(f"   Available models: {flash_models[:5]}")
        except Exception:
            pass
        for model in models_to_try:
            try:
                response = client.models.generate_content(model=model, contents="Say: WORKING")
                print(f"✅  Gemini working! Model: {model}")
                return True
            except Exception as e:
                err = str(e)
                if '429' in err or 'RESOURCE_EXHAUSTED' in err:
                    print(f"   ⚠️  {model} — quota exceeded")
                elif '404' in err or 'not found' in err.lower():
                    print(f"   ⚠️  {model} — not available")
                else:
                    print(f"   ⚠️  {model} — {err[:80]}")
                continue
        print("❌  All Gemini models failed.")
        return False
    except Exception as e:
        print(f"❌  Gemini error: {e}")
        return False


def test_sheets():
    print("\n[3] Testing Google Sheets...")

    if not settings.GOOGLE_SHEET_ID or settings.GOOGLE_SHEET_ID == 'YOUR_GOOGLE_SHEET_ID_HERE':
        print("❌  GOOGLE_SHEET_ID not set in settings.py")
        return False

    # Look for service_account.json
    sa_file = BASE_DIR / 'service_account.json'
    print(f"   Checking: {sa_file}")
    print(f"   Found: {sa_file.exists()}")

    if not sa_file.exists():
        print("❌  service_account.json not found!")
        print(f"   Place it at: {sa_file}")
        return False

    # Use service account directly
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds = service_account.Credentials.from_service_account_file(
            str(sa_file),
            scopes=['https://www.googleapis.com/auth/spreadsheets']
        )
        svc = build('sheets', 'v4', credentials=creds)

        # Write header row
        result = svc.spreadsheets().values().get(
            spreadsheetId=settings.GOOGLE_SHEET_ID,
            range="Sheet1!A1:L1"
        ).execute()

        headers = [
            "Candidate Name", "Email ID", "Phone Number", "Location",
            "Qualification", "Year of Pass Out", "Internship Start Date",
            "Internship End Date", "Internship Topic", "Work Experience",
            "Source Email", "Extracted At",
        ]
        existing = result.get('values', [])
        if not existing or existing[0] != headers:
            svc.spreadsheets().values().update(
                spreadsheetId=settings.GOOGLE_SHEET_ID,
                range="Sheet1!A1",
                valueInputOption='RAW',
                body={'values': [headers]}
            ).execute()
            print("   Header row created in sheet.")

        print(f"✅  Google Sheets connected!")
        print(f"   URL: https://docs.google.com/spreadsheets/d/{settings.GOOGLE_SHEET_ID}")
        return True

    except Exception as e:
        print(f"❌  Sheets failed: {e}")
        if 'forbidden' in str(e).lower() or '403' in str(e):
            print("\n   FIX: You need to share the Google Sheet with the service account.")
            print("   Service account email:")
            print("   resume-collector@resume-collector-492504.iam.gserviceaccount.com")
            print("\n   Steps:")
            print("   1. Open your Google Sheet")
            print("   2. Click Share (top right)")
            print("   3. Paste the email above → set Editor → click Send")
        return False


if __name__ == '__main__':
    print("=" * 55)
    print("  Resume Collector — Connection Test")
    print("=" * 55)

    imap_ok   = test_imap()
    gemini_ok = test_gemini()
    sheets_ok = test_sheets()

    print("\n" + "=" * 55)
    print(f"  IMAP Webmail  : {'✅ OK' if imap_ok   else '❌ FAILED'}")
    print(f"  Gemini AI     : {'✅ OK' if gemini_ok else '❌ FAILED'}")
    print(f"  Google Sheets : {'✅ OK' if sheets_ok else '❌ FAILED'}")
    print("=" * 55)

    if imap_ok and gemini_ok and sheets_ok:
        print("\n🎉 All systems ready! Run:")
        print("   python manage.py runserver")
        print("   python manage.py collect_resumes --loop")
    else:
        print("\n⚠️  Fix the ❌ items above before running.")
    print("=" * 55)
