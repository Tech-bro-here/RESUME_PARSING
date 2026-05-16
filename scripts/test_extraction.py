"""
test_extraction.py
Test resume parsing and AI extraction with a sample file.

Usage:
    python scripts/test_extraction.py path/to/sample_resume.pdf
    python scripts/test_extraction.py path/to/sample_resume.docx
"""

import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')

import django
django.setup()

from django.conf import settings
from resume_app.resume_parser import extract_text_from_bytes
from resume_app.ai_extractor import extract_candidate_info


def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/test_extraction.py <resume_file>")
        print("Example: python scripts/test_extraction.py sample.pdf")
        sys.exit(1)

    filepath = sys.argv[1]

    if not os.path.exists(filepath):
        print(f"❌  File not found: {filepath}")
        sys.exit(1)

    filename = os.path.basename(filepath)
    print(f"\n📄 Testing extraction on: {filename}")
    print("=" * 60)

    # Step 1: Extract text
    print("\n[Step 1] Extracting text from file...")
    with open(filepath, 'rb') as f:
        file_bytes = f.read()

    raw_text = extract_text_from_bytes(file_bytes, filename)

    if not raw_text.strip():
        print("❌  No text extracted! Check the file format.")
        sys.exit(1)

    print(f"✅  Extracted {len(raw_text)} characters.")
    print("\n--- First 500 chars of extracted text ---")
    print(raw_text[:500])
    print("---")

    # Step 2: AI extraction
    api_key = settings.GEMINI_API_KEY
    if not api_key or api_key == 'your-gemini-api-key':
        print("\n⚠️   GEMINI_API_KEY not configured in settings.py — skipping AI extraction.")
        sys.exit(0)

    print("\n[Step 2] Sending to Claude for structured extraction...")
    fields = extract_candidate_info(raw_text, api_key)

    print("\n✅  Extracted Fields:")
    print(json.dumps(fields, indent=2))


if __name__ == '__main__':
    main()
