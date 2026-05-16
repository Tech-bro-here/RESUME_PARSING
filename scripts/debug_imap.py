"""
debug_imap.py - Shows exactly what BODYSTRUCTURE returns for your emails.
This tells us why resumes are being missed.

Run: python scripts/debug_imap.py
"""

import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()

from django.conf import settings
import imaplib
import email
from email.header import decode_header

print("Connecting to IMAP...")
mail = imaplib.IMAP4_SSL(settings.IMAP_HOST, settings.IMAP_PORT)
mail.login(settings.IMAP_EMAIL, settings.IMAP_PASSWORD)
mail.select("INBOX")

# Get last 20 emails
_, messages = mail.search(None, 'ALL')
all_ids = messages[0].split()
last_20 = all_ids[-20:]  # most recent 20

print(f"\nTotal emails: {len(all_ids)}")
print(f"Checking last 20 emails for attachments...\n")
print("=" * 70)

found_resumes = 0

for eid in reversed(last_20):
    # Fetch full email
    _, msg_data = mail.fetch(eid, '(RFC822)')
    raw = msg_data[0][1]
    msg = email.message_from_bytes(raw)

    # Decode subject and sender
    def decode_val(v):
        if not v: return ''
        try:
            parts = decode_header(v)
            r = ''
            for p, enc in parts:
                r += p.decode(enc or 'utf-8', errors='replace') if isinstance(p, bytes) else str(p)
            return r.strip()
        except:
            return str(v)

    sender  = decode_val(msg.get('From',''))
    subject = decode_val(msg.get('Subject',''))

    print(f"Email #{eid.decode()}")
    print(f"  From   : {sender[:60]}")
    print(f"  Subject: {subject[:60]}")

    # Walk all MIME parts
    for part in msg.walk():
        ct = part.get_content_type()
        cd = str(part.get('Content-Disposition',''))
        fn = part.get_filename()
        size = len(part.get_payload(decode=True) or b'')

        if ct == 'multipart/mixed' or ct == 'multipart/alternative':
            continue

        if fn or 'attachment' in cd.lower() or size > 1000:
            print(f"  PART: type={ct} | disp={cd[:30]} | filename={fn} | size={size}")
            if fn:
                found_resumes += 1

    # Also check BODYSTRUCTURE
    _, bs_data = mail.fetch(eid, '(BODYSTRUCTURE)')
    bs_str = ''
    for item in bs_data:
        if isinstance(item, tuple):
            bs_str = item[1].decode('utf-8', errors='replace').lower()
    print(f"  BODYSTRUCTURE (first 200): {bs_str[:200]}")
    print()

print("=" * 70)
print(f"\nTotal attachment parts found: {found_resumes}")
print("\nNow checking BODYSTRUCTURE keywords for 'pdf','doc','msword','octet':")
print("Checking first 5 emails with attachments...")

# Check what keywords appear in BODYSTRUCTURE
keyword_counts = {}
for eid in all_ids[-100:]:
    _, bs_data = mail.fetch(eid, '(BODYSTRUCTURE)')
    for item in bs_data:
        if isinstance(item, tuple):
            bs_str = item[1].decode('utf-8', errors='replace').lower()
            for kw in ['pdf','msword','docx','openxmlformats','octet-stream','octet','doc']:
                if kw in bs_str:
                    keyword_counts[kw] = keyword_counts.get(kw, 0) + 1

print("\nKeyword frequency in last 100 emails BODYSTRUCTURE:")
for kw, count in sorted(keyword_counts.items(), key=lambda x: -x[1]):
    print(f"  '{kw}' found in {count} emails")

mail.logout()
print("\nDone.")