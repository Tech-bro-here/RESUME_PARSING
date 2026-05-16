"""
views.py — All endpoints return JSON always, never HTML.
Even on crash, returns {"status":"error","message":"..."} so browser never
sees an HTML page trying to be parsed as JSON.
"""

import threading
import csv
import logging
import traceback
from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from resume_app.models import Candidate

logger = logging.getLogger(__name__)

# Thread lock — prevents race condition between dashboard polling and pipeline thread
_status_lock = threading.Lock()

pipeline_status = {
    'running':       False,
    'stage':         '',
    'total_emails':  0,
    'resumes_found': 0,
    'processed':     0,
    'saved':         0,
    'skipped':       0,
    'errors':        [],
    'last_run':      None,
}


@ensure_csrf_cookie
def dashboard(request):
    try:
        candidates = Candidate.objects.all().order_by('-extracted_at')
        total  = candidates.count()
        synced = candidates.filter(synced_to_sheet=True).count()
        context = {
            'candidates': candidates,
            'total':      total,
            'synced':     synced,
            'unsynced':   total - synced,
            'pipeline_running': pipeline_status.get('running', False),
        }
        return render(request, 'resume_app/dashboard.html', context)
    except Exception as e:
        logger.error(f"Dashboard error: {e}\n{traceback.format_exc()}")
        return HttpResponse(f"<h2>Dashboard Error</h2><pre>{traceback.format_exc()}</pre>",
                            status=500)


def candidate_detail(request, pk):
    candidate = get_object_or_404(Candidate, pk=pk)
    return render(request, 'resume_app/candidate_detail.html', {'candidate': candidate})


def pipeline_progress(request):
    """Always returns JSON — polled every 2.5 seconds by dashboard.
    Now includes live DB count and recent candidates so the table
    updates in real time without waiting for the pipeline to finish.
    """
    try:
        from datetime import datetime
        with _status_lock:
            status = dict(pipeline_status)
        if status['last_run']:
            status['last_run'] = status['last_run'].strftime('%d %b %Y %H:%M:%S')

        # Live DB counts — always fresh from DB, not from pipeline_status
        # This fixes the "0 candidates" issue during a running pipeline
        total_db  = Candidate.objects.count()
        synced_db = Candidate.objects.filter(synced_to_sheet=True).count()
        status['db_total']    = total_db
        status['db_synced']   = synced_db
        status['db_unsynced'] = total_db - synced_db

        # Recent 5 candidates — sent to dashboard so table can live-update
        recent = list(
            Candidate.objects.order_by('-extracted_at')[:5].values(
                'pk', 'name', 'email', 'phone', 'location',
                'qualification', 'year_of_passout', 'internship_topic',
                'synced_to_sheet', 'extracted_at'
            )
        )
        for r in recent:
            if r['extracted_at']:
                r['extracted_at'] = r['extracted_at'].strftime('%d %b %Y')
        status['recent_candidates'] = recent

        return JsonResponse(status)
    except Exception as e:
        return JsonResponse({'running': False, 'stage': f'Error: {e}', 'error': str(e)})


def export_csv(request):
    try:
        candidates = Candidate.objects.all().order_by('-extracted_at')
        response   = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="candidates.csv"'
        writer = csv.writer(response)
        writer.writerow([
            'Name', 'Email', 'Phone', 'Location', 'Qualification',
            'Year of Pass Out', 'Internship Start', 'Internship End',
            'Internship Topic', 'Work Experience', 'Source Email', 'Extracted At'
        ])
        for c in candidates:
            writer.writerow([
                c.name, c.email, c.phone, c.location, c.qualification,
                c.year_of_passout, c.internship_start_date, c.internship_end_date,
                c.internship_topic, c.work_experience, c.source_email,
                c.extracted_at.strftime('%Y-%m-%d %H:%M:%S') if c.extracted_at else ''
            ])
        return response
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@require_POST
def reset_all(request):
    """Clears all candidates from DB, disk, and Google Sheet for a fresh start."""
    try:
        from django.conf import settings
        from resume_app.sheets_service import get_sheets_service, ensure_header_row
        import os, shutil

        total_before = Candidate.objects.count()

        resume_dir = os.path.join(settings.MEDIA_ROOT, 'resumes')
        if os.path.isdir(resume_dir):
            shutil.rmtree(resume_dir)
            os.makedirs(resume_dir, exist_ok=True)

        Candidate.objects.all().delete()

        sheet_cleared = False
        try:
            svc = get_sheets_service()
            svc.spreadsheets().values().clear(
                spreadsheetId=settings.GOOGLE_SHEET_ID, range='Sheet1'
            ).execute()
            ensure_header_row(svc, settings.GOOGLE_SHEET_ID)
            sheet_cleared = True
        except Exception as e:
            logger.warning(f"Sheet clear failed (DB still cleared): {e}")

        pipeline_status.update({
            'running': False,
            'stage': 'Reset complete. Click Run Now to start fresh.',
            'total_emails': 0, 'resumes_found': 0, 'processed': 0,
            'saved': 0, 'skipped': 0, 'errors': [], 'last_run': None,
        })

        return JsonResponse({'status': 'ok', 'deleted': total_before, 'sheet_cleared': sheet_cleared})
    except Exception as e:
        logger.error(f"reset_all error: {e}\n{traceback.format_exc()}")
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


def health_check(request):
    """
    Diagnostic endpoint — visit /health/ to see exactly what's working.
    Returns JSON with status of every component.
    Visit this URL first when debugging deployment issues.
    """
    from django.conf import settings
    import os

    checks = {}

    # Database
    try:
        count = Candidate.objects.count()
        checks['database'] = {'ok': True, 'candidates': count}
    except Exception as e:
        checks['database'] = {'ok': False, 'error': str(e)}

    # service_account.json
    sa_path = os.path.join(settings.BASE_DIR, 'service_account.json')
    checks['service_account_json'] = {
        'ok': os.path.exists(sa_path),
        'path': str(sa_path)
    }

    # Google Sheets
    try:
        from resume_app.sheets_service import get_sheets_service
        svc = get_sheets_service()
        checks['google_sheets'] = {'ok': True}
    except Exception as e:
        checks['google_sheets'] = {'ok': False, 'error': str(e)}

    # Gemini API key
    key = getattr(settings, 'GEMINI_API_KEY', '')
    checks['gemini_api_key'] = {
        'ok': bool(key) and 'FILL_IN' not in key,
        'set': bool(key),
        'placeholder': 'FILL_IN' in key if key else False
    }

    # IMAP settings
    imap_pass = getattr(settings, 'IMAP_PASSWORD', '')
    checks['imap_password'] = {
        'ok': bool(imap_pass) and 'FILL_IN' not in imap_pass,
        'set': bool(imap_pass)
    }

    # Google Sheet ID
    sheet_id = getattr(settings, 'GOOGLE_SHEET_ID', '')
    checks['google_sheet_id'] = {
        'ok': bool(sheet_id) and 'FILL_IN' not in sheet_id,
        'set': bool(sheet_id)
    }

    # Threading support
    try:
        import threading
        t = threading.Thread(target=lambda: None)
        t.start()
        t.join()
        checks['threading'] = {'ok': True}
    except Exception as e:
        checks['threading'] = {'ok': False, 'error': str(e)}

    all_ok = all(v.get('ok', False) for v in checks.values())
    return JsonResponse({
        'status': 'ok' if all_ok else 'issues_found',
        'checks': checks,
        'python_version': __import__('sys').version,
        'django_version': __import__('django').get_version(),
    }, indent=2)


@require_POST
def trigger_pipeline(request):
    """Always returns JSON."""
    try:
        if pipeline_status['running']:
            return JsonResponse({'status': 'already_running',
                                 'message': 'Pipeline already running.'})
        t = threading.Thread(target=_run_pipeline_background, daemon=True)
        t.start()
        return JsonResponse({'status': 'started'})
    except Exception as e:
        logger.error(f"trigger_pipeline error: {e}\n{traceback.format_exc()}")
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


@require_POST
def sync_sheets_only(request):
    """Always returns JSON."""
    try:
        if pipeline_status['running']:
            return JsonResponse({'status': 'already_running'})
        t = threading.Thread(target=_run_sync_only_background, daemon=True)
        t.start()
        return JsonResponse({'status': 'started'})
    except Exception as e:
        logger.error(f"sync_sheets_only error: {e}\n{traceback.format_exc()}")
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


# ─────────────────────────────────────────────────────────────────────────────
# Background workers
# ─────────────────────────────────────────────────────────────────────────────

def _run_sync_only_background():
    from django.conf import settings
    from resume_app.sheets_service import sync_pending_to_sheets

    global pipeline_status
    pipeline_status.update({'running': True,
                             'stage': 'Syncing to Google Sheets...', 'errors': []})
    try:
        def _upd(msg): pipeline_status['stage'] = msg
        result = sync_pending_to_sheets(settings.GOOGLE_SHEET_ID, status_callback=_upd)
        pipeline_status['saved'] = result['synced']

        total_db     = Candidate.objects.count()
        total_sheets = Candidate.objects.filter(synced_to_sheet=True).count()

        if total_db == total_sheets:
            pipeline_status['stage'] = f"✅ All synced! DB: {total_db} = Sheets: {total_sheets}"
        else:
            pipeline_status['stage'] = (
                f"⚠️ {result['synced']} synced. "
                f"DB: {total_db} | Sheets: {total_sheets} | "
                f"Still unsynced: {total_db - total_sheets}"
            )
    except Exception as e:
        logger.error(f"Sync error: {e}\n{traceback.format_exc()}")
        pipeline_status['stage'] = f'❌ Sync error: {e}'
        pipeline_status['errors'].append(str(e))
    finally:
        pipeline_status['running'] = False



def _run_pipeline_background():
    """
    Background runner for the dashboard "Run Now" button.

    FIX: Previously this duplicated ALL pipeline logic with bugs:
      - max_workers=3 (quota exhaustion, pipeline stops mid-way)
      - no rate-limit sleep between Gemini calls
      - mail.select("INBOX") called twice
      - fixes to pipeline.py had zero effect from the dashboard

    Now delegates to run_pipeline() which has all fixes applied.
    """
    from datetime import datetime
    from resume_app.pipeline import run_pipeline

    global pipeline_status
    with _status_lock:
        pipeline_status.update({
            'running':       True,
            'stage':         'Starting...',
            'total_emails':  0,
            'resumes_found': 0,
            'processed':     0,
            'saved':         0,
            'skipped':       0,
            'errors':        [],
            'last_run':      datetime.now(),
        })

    def _upd(msg):
        with _status_lock:
            pipeline_status['stage'] = msg

    try:
        summary = run_pipeline(status_callback=_upd)

        with _status_lock:
            pipeline_status['processed']     = summary.get('processed', 0)
            pipeline_status['saved']         = summary.get('new_candidates', 0)
            pipeline_status['resumes_found'] = summary.get('total_emails', 0)
            pipeline_status['errors']        = summary.get('errors', [])

        saved  = pipeline_status['saved']
        errors = len(pipeline_status['errors'])
        total_db = Candidate.objects.count()
        synced   = Candidate.objects.filter(synced_to_sheet=True).count()

        if errors == 0:
            _upd(f"✅ Complete! Saved {saved} new. DB: {total_db} | Sheets: {synced}")
        else:
            _upd(f"⚠️ Done. Saved {saved} new, {errors} error(s). DB: {total_db} | Sheets: {synced}")

    except Exception as e:
        logger.error(f"Pipeline error: {e}\n{traceback.format_exc()}")
        _upd(f'❌ Error: {str(e)}')
        with _status_lock:
            pipeline_status['errors'].append(str(e))
    finally:
        with _status_lock:
            pipeline_status['running'] = False