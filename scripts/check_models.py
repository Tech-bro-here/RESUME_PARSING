"""
check_models.py
Lists ALL models available for your Gemini API key.
Run: python scripts/check_models.py
"""

import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'resume_collector.settings')
import django
django.setup()
from django.conf import settings
from google import genai

print("Checking models for your API key...")
print("=" * 55)

client = genai.Client(api_key=settings.GEMINI_API_KEY)

try:
    models = list(client.models.list())
    print(f"Found {len(models)} models:\n")
    for m in models:
        print(f"  → {m.name}")
except Exception as e:
    print(f"Error listing models: {e}")

print("\n" + "=" * 55)
print("Now testing each model with a simple prompt...\n")

test_models = [
    "gemini-1.5-flash",
    "gemini-1.5-flash-8b", 
    "gemini-1.0-pro",
    "gemini-pro",
    "gemini-2.0-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.5-flash",
    "gemini-2.5-pro",
]

for model in test_models:
    try:
        response = client.models.generate_content(
            model=model,
            contents="Say: WORKING"
        )
        print(f"✅  {model}  →  {response.text.strip()}")
    except Exception as e:
        err = str(e)
        if '429' in err:
            print(f"⏳  {model}  →  QUOTA EXCEEDED (key exists but limit hit)")
        elif '404' in err or 'not found' in err.lower():
            print(f"❌  {model}  →  NOT AVAILABLE for this key")
        else:
            print(f"⚠️  {model}  →  {err[:100]}")

print("=" * 55)
