# Resume Collector – Django Backend

Automatically collects resumes from Gmail, extracts candidate data using Claude AI, and stores results in Google Sheets.

---

## Architecture

```
Gmail Inbox
    ↓  (Gmail API)
Django Backend
    ↓  (pypdf / python-docx)
Text Extraction
    ↓  (Anthropic Claude API)
Structured Data Extraction
    ↓
SQLite Database  +  Google Sheets
```

---

## Prerequisites

| Requirement | Purpose |
|---|---|
| Python 3.10+ | Runtime |
| Google Cloud Project | Gmail + Sheets API access |
| Anthropic API Key | Claude-powered resume parsing |
| Google Sheet (blank) | Where candidate data is stored |

---

## Step-by-Step Setup

### 1. Clone / place the project

```bash
cd resume_collector
```

### 2. Create virtual environment and install dependencies

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Set up Google Cloud credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (e.g., "Resume Collector")
3. Enable these two APIs:
   - **Gmail API**
   - **Google Sheets API**
4. Go to **Credentials → Create Credentials → OAuth 2.0 Client ID**
5. Application type: **Desktop app**
6. Download the JSON file → rename it to **`credentials.json`**
7. Place `credentials.json` in the project root (same folder as `manage.py`)

### 4. Create a Google Sheet

1. Go to [Google Sheets](https://sheets.google.com) and create a blank sheet
2. Copy the Sheet ID from the URL:
   - URL: `https://docs.google.com/spreadsheets/d/`**`1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgVE2upms`**`/edit`
   - The bold part is your Sheet ID

### 5. Configure settings

Edit `resume_collector/settings.py`:

```python
ANTHROPIC_API_KEY = 'your-actual-anthropic-api-key'
GOOGLE_SHEET_ID   = 'your-google-sheet-id'
```

Or use environment variables (recommended for production):

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
export GOOGLE_SHEET_ID="1BxiMVs0XRA..."
```

### 6. Run first-time Google authentication

```bash
python scripts/setup_google.py
```

This opens a browser window. Sign in with the Gmail account you want to monitor and click **Allow**. This creates `token.json` which is reused on subsequent runs.

### 7. Initialize the database

```bash
python manage.py migrate
python manage.py createsuperuser    # optional, for admin panel
```

### 8. Test with a sample resume (optional)

```bash
python scripts/test_extraction.py path/to/your_resume.pdf
```

---

## Running the System

### Option A: Run once manually

```bash
python manage.py collect_resumes
```

### Option B: Run in continuous loop

```bash
python manage.py collect_resumes --loop --interval 120   # check every 2 minutes
```

### Option C: Schedule with cron (Linux/Mac)

```bash
crontab -e
```

Add this line to check every 5 minutes:
```
*/5 * * * * cd /path/to/resume_collector && /path/to/venv/bin/python manage.py collect_resumes >> /var/log/resume_collector.log 2>&1
```

### Option D: Web dashboard + manual trigger

```bash
python manage.py runserver
```

Open [http://localhost:8000](http://localhost:8000) to:
- View all collected candidates
- Click **Run Pipeline Now** to trigger manually
- See sync status to Google Sheets

---

## Google Sheets Output

The sheet will have these columns (auto-created):

| Column | Description |
|---|---|
| Candidate Name | Full name |
| Email ID | Email address |
| Phone Number | Phone with country code if present |
| Location | City/State/Country |
| Qualification | Highest degree |
| Year of Pass Out | Graduation year |
| Internship Start Date | Internship start |
| Internship End Date | Internship end |
| Internship Topic | Subject/title of internship |
| Work Experience | Summary of experience |
| Source Email | Sender's email |
| Extracted At | Timestamp |

---

## Supported Resume Formats

| Format | Library Used |
|---|---|
| `.pdf` | pypdf (fallback: pdfminer.six) |
| `.docx` | python-docx |
| `.doc` | docx2txt (fallback: antiword) |

---

## Project Structure

```
resume_collector/
├── manage.py
├── requirements.txt
├── credentials.json          ← YOU provide this
├── token.json                ← auto-generated after first auth
├── db.sqlite3                ← auto-generated
├── media/resumes/            ← downloaded resume files
│
├── resume_collector/         ← Django project config
│   ├── settings.py
│   └── urls.py
│
├── resume_app/               ← Main application
│   ├── models.py             ← Candidate model
│   ├── pipeline.py           ← Orchestration logic
│   ├── gmail_service.py      ← Gmail API integration
│   ├── resume_parser.py      ← PDF/DOC/DOCX text extraction
│   ├── ai_extractor.py       ← Claude AI field extraction
│   ├── sheets_service.py     ← Google Sheets integration
│   ├── views.py              ← Web dashboard
│   ├── admin.py              ← Django admin config
│   ├── management/commands/
│   │   └── collect_resumes.py   ← CLI command
│   └── templates/resume_app/
│       ├── dashboard.html
│       └── candidate_detail.html
│
└── scripts/
    ├── setup_google.py       ← First-time Google auth
    └── test_extraction.py    ← Test a single resume file
```

---

## Troubleshooting

**`credentials.json not found`**
→ Follow Step 3 above. The file must be in the project root.

**`Token has been expired or revoked`**
→ Delete `token.json` and re-run `python scripts/setup_google.py`

**`No text extracted from resume`**
→ The PDF may be image-based (scanned). Try running OCR with: `pip install pytesseract` and install Tesseract on your OS.

**`Anthropic API error`**
→ Check your `ANTHROPIC_API_KEY` in settings.py. Get one at https://console.anthropic.com/

**`.doc` files not parsing**
→ Install `antiword`: `sudo apt install antiword` (Linux) or install `docx2txt`: `pip install docx2txt`
