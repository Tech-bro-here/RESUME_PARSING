"""
imap_service.py — Fetches only genuine resume emails from webmail.

Fixes:
1. Removed no_ct fallback that was including plain-text marketing emails
2. Raised min file size to 5KB (real resumes are never smaller)
3. Only includes emails where Content-Type clearly indicates attachments
4. Skips known non-resume sender domains
"""

import imaplib
import email
import hashlib
import logging
import re
import ssl
from email.header import decode_header
from pathlib import Path

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {'.pdf', '.doc', '.docx'}

# Filename keywords that almost certainly mean the file is NOT a resume
NON_RESUME_FILENAME_KEYWORDS = {
    'brochure', 'certificate', 'form', 'portfolio', 'profile',
    'agreement', 'contract', 'invoice', 'registration', 'syllabus',
    'tutorial', 'course', 'company', 'corporate', 'corp', 'inc',
    'offer_letter', 'appointment', 'joining', 'completion',
    'django', 'html', 'javascript', 'python', 'css', 'java',
    'react', 'angular', 'node', 'sql', 'linux',  # course material
    'presentation', 'report', 'proposal', 'quotation',
    'letter_from', 'department', 'services_agreement',
}

# Marketing/newsletter domains to always skip
SKIP_DOMAINS = {
    'indeed.com', 'linkedin.com', 'naukri.com', 'monster.com',
    'shine.com', 'glassdoor.com', 'foundit.in', 'timesjobs.com',
    'notifications.google.com', 'mail.google.com',
    'bounce.', 'mailer.', 'newsletter.', 'noreply.',
    'notifications.', 'alerts.', 'updates.',
}

# Content-Type keywords that indicate an email has file attachments
ATTACHMENT_CT_KEYWORDS = [
    'multipart/mixed',       # standard email with attachments
    'multipart/related',     # HTML email with inline attachments
    'application/pdf',
    'application/msword',
    'application/vnd.openxmlformats',
    'application/octet-stream',
]

# Minimum file size for a real resume (5KB)
MIN_RESUME_SIZE = 5000


def get_imap_connection(host, email_address, password, port=993, use_ssl=True):
    try:
        mail = imaplib.IMAP4_SSL(host, port) if use_ssl else imaplib.IMAP4(host, port)
        mail.login(email_address, password)
        # Set socket timeout — prevents "EOF occurred in violation of protocol"
        # by ensuring slow/dropped connections fail fast instead of hanging forever.
        try:
            mail.socket().settimeout(60)
        except Exception:
            pass
        logger.info(f"IMAP connected: {email_address}")
        return mail
    except Exception as e:
        logger.error(f"IMAP login failed: {e}")
        raise


def fetch_resume_emails(mail, processed_ids: set, status_callback=None) -> list:
    """
    Fetch emails that genuinely have resume attachments.

    Step 1: Header-only fetch — filter by Content-Type and sender domain.
            Only includes emails where headers clearly show attachments.
    Step 2: Full download only for emails that passed Step 1.
    Step 3: Extract attachments (PDF/DOC/DOCX ≥ 5KB only).
    Step 4: Skip already-processed using stable MD5 ID.

    status_callback: optional callable(str) — called with progress messages
                     so the dashboard can show what is actually happening
                     instead of showing "Scanning inbox..." for minutes.
    """
    def _upd(msg):
        if status_callback:
            status_callback(msg)

    results = []

    try:
        mail.select("INBOX")
        status, messages = mail.search(None, 'ALL')
        if status != 'OK' or not messages[0]:
            return []

        all_ids = messages[0].split()
        total = len(all_ids)
        logger.info(f"Total emails in inbox: {total}")
        _upd(f"Scanning {total} emails for resume attachments...")

        # ── Step 1: Header pre-filter ─────────────────────────────────────────
        candidate_ids = []
        batch_size    = 100

        for i in range(0, len(all_ids), batch_size):
            batch  = all_ids[i:i + batch_size]
            id_str = b','.join(batch).decode()

            try:
                status, data = mail.fetch(
                    id_str,
                    '(BODY.PEEK[HEADER.FIELDS (FROM CONTENT-TYPE)])'
                )
                if status != 'OK':
                    # Fetch failed — skip this batch entirely (don't blindly include)
                    logger.warning(f"Header fetch failed for batch {i} — skipping batch")
                    continue

                for item in data:
                    if not isinstance(item, tuple):
                        continue
                    try:
                        header_str = item[1].decode('utf-8', errors='replace').lower()
                        msg_num    = item[0].decode().split()[0]

                        # Skip marketing/newsletter senders
                        sender_match = re.search(r'from:.*?@([a-z0-9.\-]+)', header_str)
                        if sender_match:
                            domain = sender_match.group(1)
                            if any(skip in domain for skip in SKIP_DOMAINS):
                                continue

                        # ONLY include if Content-Type clearly shows attachments
                        # Removed the no_ct fallback — it was catching plain emails
                        has_attachment = any(
                            kw in header_str for kw in ATTACHMENT_CT_KEYWORDS
                        )
                        if has_attachment:
                            candidate_ids.append(msg_num.encode())

                    except Exception:
                        continue

            except Exception as e:
                logger.warning(f"Header batch {i} error: {e}")
                continue

        # Deduplicate
        seen = set()
        candidate_ids = [x for x in candidate_ids
                         if not (x in seen or seen.add(x))]
        logger.info(f"Emails passing header filter: {len(candidate_ids)}")

        if not candidate_ids:
            _upd(f"Scanned {total} emails — no new resume attachments found.")
            return []

        _upd(f"Found {len(candidate_ids)} emails with attachments — downloading resumes...")

        # ── Step 2 & 3: Full fetch + extract attachments ──────────────────────
        total_candidates = len(candidate_ids)
        for idx, eid in enumerate(reversed(candidate_ids), 1):  # newest first
            # ── NOOP keepalive every 5 emails ────────────────────────────────
            # Prevents "EOF occurred in violation of protocol" (_ssl.c:2417).
            # The IMAP server drops idle SSL connections after ~30-60s.
            # NOOP tells the server "still here" and resets the idle timer.
            if idx % 5 == 0:
                try:
                    mail.noop()
                except Exception:
                    pass  # if NOOP fails, the next fetch will catch the real error

            try:
                status, msg_data = mail.fetch(eid, '(RFC822)')
                if status != 'OK' or not msg_data or not msg_data[0]:
                    continue

                raw_email = msg_data[0][1]
                if not raw_email:
                    continue

                msg      = email.message_from_bytes(raw_email)
                sender   = _decode_val(msg.get('From', ''))
                subject  = _decode_val(msg.get('Subject', ''))
                date_str = msg.get('Date', '')

                attachments = _extract_attachments(msg)
                if not attachments:
                    continue

                _upd(f"Downloading resumes {idx}/{total_candidates} — {len(results)} found so far...")

                # ── Step 4: Stable ID dedup ───────────────────────────────────
                new_atts = []
                for att in attachments:
                    sid = _make_stable_id(sender, att['filename'], date_str)
                    if sid in processed_ids:
                        logger.debug(f"Already done: {att['filename']}")
                        continue
                    att['stable_id'] = sid
                    new_atts.append(att)

                if new_atts:
                    results.append({
                        'stable_id':   eid.decode(),
                        'sender':      sender,
                        'subject':     subject,
                        'attachments': new_atts,
                    })

            except (ssl.SSLError, OSError, imaplib.IMAP4.abort, imaplib.IMAP4.error) as e:
                # SSL/network drop — log and skip this email, don't crash the whole run
                logger.warning(f"SSL/network error on email {eid} ({idx}/{total_candidates}): {e} — skipping")
                continue
            except Exception as e:
                logger.error(f"Error reading email {eid}: {e}")
                continue

    except Exception as e:
        logger.error(f"Fatal error: {e}")

    logger.info(f"New resume emails to process: {len(results)}")
    return results


fetch_unread_resume_emails = fetch_resume_emails


def _is_resume_filename(filename: str) -> bool:
    """
    Return True only if the filename suggests this could be a resume/CV.
    Rejects obvious brochures, certificates, company profiles, forms, etc.
    """
    name_lower = filename.lower().replace('-', '_').replace(' ', '_')
    for kw in NON_RESUME_FILENAME_KEYWORDS:
        if kw in name_lower:
            logger.debug(f"Skipping non-resume filename: {filename} (matched '{kw}')")
            return False
    return True


def _extract_attachments(msg) -> list[dict]:
    """Extract resume files (PDF/DOC/DOCX ≥ 5KB) from all MIME parts."""
    attachments = []
    seen = set()

    for part in msg.walk():
        if part.get_content_maintype() == 'multipart':
            continue

        # Get filename
        filename = part.get_filename()
        if not filename:
            ct = part.get('Content-Type', '')
            m  = re.search(r'name=["\']?([^"\';\r\n]+)["\']?', ct, re.IGNORECASE)
            if m:
                filename = m.group(1).strip()

        if not filename:
            continue

        filename = _decode_val(filename).strip()
        filename = Path(filename).name  # strip any path prefix
        ext      = Path(filename).suffix.lower()

        if ext not in ALLOWED_EXTENSIONS:
            continue

        # Skip filenames that clearly aren't resumes
        if not _is_resume_filename(filename):
            continue

        key = filename.lower()
        if key in seen:
            continue
        seen.add(key)

        file_data = part.get_payload(decode=True)

        # Must be at least 5KB — real resumes are never smaller
        if not file_data or len(file_data) < MIN_RESUME_SIZE:
            logger.debug(f"Skipping tiny file: {filename} ({len(file_data or b'')} bytes)")
            continue

        attachments.append({
            'filename':  filename,
            'data':      file_data,
            'mime_type': part.get_content_type(),
        })

    return attachments


def _make_stable_id(sender: str, filename: str, date_str: str) -> str:
    m = re.search(r'<(.+?)>', sender.lower())
    sender_clean = m.group(1) if m else sender.lower().strip()
    raw = f"{sender_clean}|{filename.lower().strip()}|{date_str}"
    return hashlib.md5(raw.encode()).hexdigest()


def _decode_val(value: str) -> str:
    if not value:
        return ''
    try:
        parts = decode_header(value)
        result = ''
        for part, enc in parts:
            if isinstance(part, bytes):
                result += part.decode(enc or 'utf-8', errors='replace')
            else:
                result += str(part)
        return result.strip()
    except Exception:
        return str(value)