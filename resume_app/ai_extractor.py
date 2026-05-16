"""
ai_extractor.py  —  v4  (network resilience + 503 handling)

FIXES IN THIS VERSION:
  1. 503 UNAVAILABLE now treated same as 429 (retry after wait).
     gemini-2.5-flash returned 503 "high demand" — old code logged it as
     a fatal error and skipped to next model. Now waits 30s and retries.

  2. Network drop (getaddrinfo failed / DNS failure) now retries after 15s.
     Old code: treated as fatal error, moved to next model.
     Now: waits 15s for network to recover, then retries same model.

  3. Rate limit wait increased 60s → 65s.
     The Gemini free-tier quota window is exactly 60 seconds.
     Waiting exactly 60s sometimes hits the boundary — 65s gives a safe margin.

  4. After ALL models fail (full network outage), wait 30s then retry
     from the first model instead of falling back to regex-only immediately.
     One retry cycle gives the network time to recover.

  5. GEMINI_TIMEOUT_SECONDS kept at 30s (correct — sequential calls, no starvation).

  6. All other fixes from v3 retained:
     - Direct call (no nested executor)
     - 4s rate-limit sleep between calls
     - PARALLEL_WORKERS=1 in pipeline
     - Qualification normalization
     - Location cleanup
     - Quote stripping from topics
"""

import json
import logging
import re
import time
from google import genai

logger = logging.getLogger(__name__)

MODELS_TO_TRY = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-1.5-flash",
]

GEMINI_TIMEOUT_SECONDS  = 30
GEMINI_RATE_LIMIT_DELAY = 4    # seconds between calls (free tier = 15 req/min)
QUOTA_WAIT_SECONDS      = 65   # FIX 3: 65s > 60s quota window boundary
NETWORK_RETRY_WAIT      = 15   # FIX 2: wait for network recovery

_client_cache: dict[str, genai.Client] = {}


def _get_client(api_key: str) -> genai.Client:
    if api_key not in _client_cache:
        _client_cache[api_key] = genai.Client(api_key=api_key)
    return _client_cache[api_key]


GEMINI_PROMPT = """\
You are a resume data extractor. Extract the following fields from the resume text below.
Return ONLY a valid JSON object — no explanation, no markdown, no code fences.

FIELD RULES — follow every rule exactly:

"candidate_name":
  - The person's full name only.
  - Usually the first prominent line at the top of the resume.
  - NEVER return section headings: WORK EXPERIENCE, EDUCATION, SKILLS, SUMMARY,
    OBJECTIVE, PROFILE, CONTACT, PERSONAL DETAILS, DECLARATION, REFERENCES.
  - NEVER return a name that contains digits or special characters.
  - If unsure, return null.

"email":
  - Email address only, exactly as written.

"phone":
  - Phone number only. Include country code (+91) if present.
  - Only digits, spaces, +, -, () allowed.

"location":
  - City or district name ONLY. Maximum 4 words.
  - Examples of CORRECT: "Kochi", "Ernakulam", "Bangalore", "Thrissur, Kerala"
  - NEVER return a full address, street name, house name, or pin code.
  - NEVER return text with "(H)", "(P)", "(PO)", "(Via)" — those are address parts.
  - NEVER return a phrase or sentence from the resume body.
  - Strip any leading dashes or symbols (return "Kerala" not "– Kerala").
  - If the value is not clearly a city/district/state name, return null.

"qualification":
  - Highest degree abbreviation or name. Always properly capitalized.
  - Examples: "B.Tech", "MBA", "MCA", "M.Tech", "Diploma", "B.Sc", "Post Graduate"
  - NEVER return lowercase like "ma", "be", "ba", "mba" — always capitalize properly.
  - NEVER return a sentence, description, years, or college names.
  - Return ONLY the degree name/abbreviation.

"year_of_passout":
  - 4-digit graduation year from the EDUCATION section ONLY.
  - Range: 2010 to 2030. Return as a plain string e.g. "2023".
  - NEVER pick a year from work experience, internship, or project sections.

"internship_start_date":
  - Start date from the internship/training section only.
  - Format: "Month Year" e.g. "June 2023". Null if not present.

"internship_end_date":
  - End date from the internship/training section only. Null if not present.

"internship_topic":
  - The PROJECT TITLE or TOPIC — NOT the job designation or company name.
  - CORRECT: "Machine Learning based Crop Disease Detection", "Electric Vehicles"
  - WRONG: "Developer Intern", "Software Trainee", "Web Developer"
  - Do NOT include surrounding quotes in your answer.
  - Null if no meaningful project title found.

"work_experience":
  - One-line summary: years + role/company, OR "Fresher" if no experience.
  - Examples: "2 years as Software Developer at TCS", "Fresher"

If a field is not present, return null. Return ONLY the JSON object.

Resume text:
---
{resume_text}
---"""


# =============================================================================
# VALIDATION + NORMALIZATION
# =============================================================================

SECTION_HEADERS = {
    'work experience', 'experience', 'education', 'skills', 'summary',
    'objective', 'career objective', 'professional summary', 'profile',
    'personal profile', 'contact', 'personal details', 'personal information',
    'projects', 'achievements', 'certifications', 'declaration', 'references',
    'hobbies', 'interests', 'languages', 'internship', 'training',
    'employment', 'qualifications', 'academic', 'about me', 'overview',
}

BAD_LOCATION_WORDS = {
    'queries', 'policy', 'completion', 'company', 'employee', 'update',
    'management', 'responsible', 'handling', 'maintaining', 'preparing',
    'assist', 'support', 'report', 'coordinate', 'monitor', 'ensure',
    'budget', 'process', 'procedure', 'department', 'recruitment',
    'detection', 'semester', 'board', 'university', 'college', 'school',
}

BAD_QUAL_WORDS = {
    'experience', 'working', 'managed', 'responsible', 'skills',
    'developed', 'handled', 'years', 'month', 'present', 'currently',
}

_QUAL_MAP = {
    'btech': 'B.Tech',  'b.tech': 'B.Tech',
    'mtech': 'M.Tech',  'm.tech': 'M.Tech',
    'be':    'B.E',     'b.e':    'B.E',
    'me':    'M.E',     'm.e':    'M.E',
    'bca':   'BCA',     'mca':    'MCA',
    'bsc':   'B.Sc',    'b.sc':   'B.Sc',
    'msc':   'M.Sc',    'm.sc':   'M.Sc',
    'mba':   'MBA',     'bba':    'BBA',
    'bcom':  'B.Com',   'b.com':  'B.Com',
    'mcom':  'M.Com',   'm.com':  'M.Com',
    'ba':    'BA',      'ma':     'MA',
    'phd':   'Ph.D',    'ph.d':   'Ph.D',
    'iti':   'ITI',     'sslc':   'SSLC',   'hsc': 'HSC',
}


def _normalize_qualification(qual: str) -> str:
    if not qual:
        return qual
    key = qual.lower().strip()
    if key in _QUAL_MAP:
        return _QUAL_MAP[key]
    key_nodot = key.replace('.', '')
    if key_nodot in _QUAL_MAP:
        return _QUAL_MAP[key_nodot]
    return qual.title()


def _clean_location(loc: str) -> str:
    if not loc:
        return loc
    cleaned = re.sub(r'^[\s\-–—~•*]+', '', loc).strip()
    cleaned = re.sub(r'[\s\-–—~•*]+$', '', cleaned).strip()
    return cleaned


def validate_and_sanitize(fields: dict) -> dict:
    out = dict(fields)

    # Name
    name = out.get('name', '').strip()
    if name:
        if (name.lower() in SECTION_HEADERS
                or any(h in name.lower() for h in SECTION_HEADERS)
                or any(c.isdigit() for c in name)
                or len(name) > 60
                or (len(name.split()) == 1 and name.isupper() and len(name) < 4)):
            logger.warning(f"Rejected name: {repr(name)}")
            out['name'] = ''

    # Location
    loc = _clean_location(out.get('location', '').strip())
    out['location'] = loc
    if loc:
        if (len(loc) > 60
                or any(w in loc.lower() for w in BAD_LOCATION_WORDS)
                or len(loc.split()) > 7
                or re.search(r'\d{4,}', loc)
                or re.search(r'\(H\)|\(P\)|\(PO\)|\(Via\)', loc, re.IGNORECASE)
                or re.search(r'[A-Za-z]+\([A-Z]\)', loc)):
            logger.warning(f"Rejected location: {repr(loc)}")
            out['location'] = ''

    # Qualification
    qual = out.get('qualification', '').strip()
    if qual:
        qual_norm = _normalize_qualification(qual)
        if (len(qual_norm.replace('.', '').replace(' ', '')) < 2
                or any(w in qual_norm.lower() for w in BAD_QUAL_WORDS)
                or len(qual_norm) > 100):
            logger.warning(f"Rejected qualification: {repr(qual)}")
            out['qualification'] = ''
        else:
            out['qualification'] = qual_norm

    # Year
    year = out.get('year_of_passout', '').strip()
    if year:
        m = re.search(r'\d{4}', year)
        if m:
            y = int(m.group())
            if not (2010 <= y <= 2030):
                logger.warning(f"Rejected year: {repr(year)}")
                out['year_of_passout'] = ''
            else:
                out['year_of_passout'] = str(y)
        else:
            out['year_of_passout'] = ''

    # Topic
    topic = out.get('internship_topic', '').strip().strip('"\'')
    out['internship_topic'] = topic
    if topic:
        if (len(topic) < 4
                or re.match(
                    r'^(developer|engineer|analyst|intern\b|trainee|& .+|and .+|'
                    r'development intern|software intern|web intern|data intern|'
                    r'python intern|java intern|ml intern|at |in )',
                    topic.lower())):
            logger.warning(f"Rejected topic: {repr(topic)}")
            out['internship_topic'] = ''

    # Phone
    phone = out.get('phone', '').strip()
    if phone:
        digits = re.sub(r'\D', '', phone)
        if len(digits) < 10 or len(digits) > 13:
            logger.warning(f"Rejected phone: {repr(phone)}")
            out['phone'] = ''

    return out


# =============================================================================
# Resume heuristic
# =============================================================================

def _is_likely_resume(text: str) -> bool:
    t = text.lower()
    signals = [
        bool(re.search(r'[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}', t)),
        bool(re.search(r'(?:\+91|\b[6-9]\d{9}\b)', text)),
        bool(re.search(
            r'\b(education|qualification|degree|university|college|school|'
            r'b\.?tech|m\.?tech|bca|mca|b\.?sc|m\.?sc|mba|bba|diploma|'
            r'b\.?e\b|m\.?e\b|engineering|graduation)\b', t)),
        bool(re.search(
            r'\b(experience|worked at|working at|employment|'
            r'internship|intern|training|project)\b', t)),
        bool(re.search(r'\b(skills?|proficiency|expertise|technologies|tools)\b', t)),
        bool(re.search(
            r'\b(resume|curriculum vitae|\bcv\b|career objective|'
            r'professional summary|personal profile|about me)\b', t)),
        bool(re.search(r'\b20(1[5-9]|2[0-9])\b', text)),
        bool(re.search(
            r'\b(date of birth|dob|gender|nationality|father|mother|'
            r'marital status|languages known|declaration)\b', t)),
    ]
    return sum(signals) >= 3


# =============================================================================
# Regex extraction
# =============================================================================

def _regex_extract(text: str) -> dict:
    result = _empty_candidate()

    m = re.search(r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}', text)
    if m:
        result['email'] = m.group().strip()

    for pattern in [
        r'(?:\+91[\s\-]?)?\b[6-9]\d{9}\b',
        r'(?:\+?[0-9]{1,3}[\s\-]?)?[\(]?[0-9]{3,5}[\)\s\-]?[0-9]{3,5}[\s\-]?[0-9]{3,5}',
    ]:
        m = re.search(pattern, text)
        if m:
            phone = re.sub(r'[^\d+]', '', m.group())
            if 10 <= len(phone) <= 13:
                result['phone'] = m.group().strip()
                break

    lines = [l.strip() for l in text.split('\n') if l.strip()]
    SKIP = {
        '@', 'http', 'resume', 'curriculum', 'vitae', 'cv', 'objective',
        'summary', 'profile', 'address', 'phone', 'email', 'contact',
        'mobile', 'tel', 'linkedin', 'github', 'personal', 'detail',
        'declaration', 'reference', 'skill', 'education', 'experience',
        'project', 'language', 'hobby', 'certificate', 'achievement',
    }
    for line in lines[:15]:
        if any(s in line.lower() for s in SKIP):
            continue
        if any(c.isdigit() for c in line):
            continue
        if any(c in line for c in ['@', '/', '\\', '|', '_', '(', ')', ':']):
            continue
        words = line.split()
        if 2 <= len(words) <= 4 and all(w[0].isupper() for w in words if w) and len(line) < 50:
            result['name'] = line
            break

    m = re.search(
        r'(?:location|address|city|place|residing|native|hometown)[:\s]+([^\n,]{3,50})',
        text, re.IGNORECASE
    )
    if m:
        candidate_loc = _clean_location(m.group(1).strip())
        if len(candidate_loc.split()) <= 5 and not re.search(r'\d{4,}', candidate_loc):
            result['location'] = candidate_loc
    else:
        cities = [
            'Mumbai', 'Delhi', 'Bangalore', 'Bengaluru', 'Chennai', 'Kolkata',
            'Hyderabad', 'Pune', 'Ahmedabad', 'Noida', 'Gurgaon', 'Gurugram',
            'Jaipur', 'Chandigarh', 'Coimbatore', 'Mysuru', 'Mysore',
            'Kochi', 'Ernakulam', 'Thiruvananthapuram', 'Trivandrum',
            'Kozhikode', 'Calicut', 'Thrissur', 'Trichur',
            'Palakkad', 'Kollam', 'Kannur', 'Kottayam', 'Malappuram',
            'Alappuzha', 'Alleppey', 'Idukki', 'Wayanad', 'Kasaragod',
            'Pathanamthitta', 'Angamaly', 'Aluva', 'Kalamassery',
            'Perumbavoor', 'Muvattupuzha', 'Kothamangalam', 'Irinjalakuda',
            'Guruvayur', 'Chalakudy', 'Kunnamkulam', 'Ottapalam',
            'Manjeri', 'Tirur', 'Ponnani', 'Thalassery', 'Vatakara',
            'Neyyattinkara', 'Attingal', 'Varkala', 'Kayamkulam',
            'Changanacherry', 'Pala', 'Thodupuzha', 'Munnar',
        ]
        for city in cities:
            if re.search(r'\b' + re.escape(city) + r'\b', text, re.IGNORECASE):
                result['location'] = city
                break

    m = re.search(
        r'\b(B\.?Tech|M\.?Tech|B\.?E|M\.?E|BCA|MCA|B\.?Sc|M\.?Sc|MBA|BBA|'
        r'B\.?Com|M\.?Com|BA|MA|PhD|Ph\.?D|Diploma|ITI|SSLC|HSC|12th|10th|'
        r'Bachelor[^\n]{0,30}|Master[^\n]{0,30}|Post\s*Graduate)',
        text, re.IGNORECASE
    )
    if m:
        qual = m.group().strip()
        qual = re.split(r'\s+(in|from|at|with|\d)', qual, maxsplit=1, flags=re.IGNORECASE)[0]
        result['qualification'] = _normalize_qualification(qual.strip())

    result['year_of_passout'] = _extract_passout_year(text)

    intern_section = re.search(
        r'(?:internship|intern|training|industrial training)[^\n]*\n(.*?)(?:\n\n|\Z)',
        text, re.IGNORECASE | re.DOTALL
    )
    if intern_section:
        sec = intern_section.group(1)[:500]
        date_m = re.search(
            r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,]+20\d{2})'
            r'\s*(?:to|-|–|till)\s*'
            r'((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,]+20\d{2}'
            r'|present|ongoing|current)',
            sec, re.IGNORECASE
        )
        if date_m:
            result['internship_start_date'] = date_m.group(1).strip()
            result['internship_end_date']   = date_m.group(2).strip()
        topic_m = re.search(
            r'(?:topic|project|title|work on|on)[:\s]+([^\n]{5,100})',
            sec, re.IGNORECASE
        )
        if topic_m:
            result['internship_topic'] = topic_m.group(1).strip().strip('"\'')

    if re.search(r'fresher|fresh\s*graduate|no\s*experience', text, re.IGNORECASE):
        result['work_experience'] = 'Fresher'
    else:
        m = re.search(
            r'(\d+\.?\d*)\s*(?:\+\s*)?years?\s*(?:of\s*)?(?:experience|exp)',
            text, re.IGNORECASE
        )
        if m:
            result['work_experience'] = m.group().strip()
        elif re.search(r'experience|worked at|working at|employed', text, re.IGNORECASE):
            result['work_experience'] = 'Has experience'

    return result


def _extract_passout_year(text: str) -> str:
    lines = text.split('\n')
    edu_start = None
    for i, line in enumerate(lines):
        if re.search(
            r'\b(education|qualification|academic|degree|university|college)\b',
            line, re.IGNORECASE
        ):
            edu_start = i
            break
    if edu_start is not None:
        edu_text = '\n'.join(lines[edu_start: edu_start + 25])
        years = re.findall(r'\b(20[0-9]{2})\b', edu_text)
        grad_years = [y for y in years if 2010 <= int(y) <= 2030]
        if grad_years:
            return max(grad_years, key=lambda y: int(y))
    m = re.search(
        r'\b(?:B\.?Tech|M\.?Tech|B\.?E|M\.?E|BCA|MCA|B\.?Sc|M\.?Sc|'
        r'MBA|BBA|Diploma|Bachelor|Master|Graduate)\b'
        r'.{0,80}?\b(20[0-9]{2})\b',
        text, re.IGNORECASE | re.DOTALL
    )
    if m:
        year = m.group(1)
        if 2010 <= int(year) <= 2030:
            return year
    return ''


# =============================================================================
# Gemini — direct call, rate-throttled, resilient to 503 + network drops
# =============================================================================

def _gemini_call_direct(api_key: str, model: str, prompt: str) -> dict:
    client = _get_client(api_key)
    response = client.models.generate_content(model=model, contents=prompt)
    data = _safe_parse_json(response.text.strip())
    return _normalize_fields(data)


def _gemini_extract(resume_text: str, api_key: str) -> dict:
    """
    Call Gemini with full resilience:
    - 4s sleep before each call (rate limit)
    - 429 / quota: wait 65s, retry same model once
    - 503 / overloaded: wait 30s, retry same model once  (FIX 1)
    - network error: wait 15s, retry same model once     (FIX 2)
    - After all models fail: wait 30s, retry once from top (FIX 4)
    """
    prompt = GEMINI_PROMPT.format(resume_text=resume_text[:10000])

    for retry_cycle in range(2):  # FIX 4: one full retry cycle after all fail
        for model in MODELS_TO_TRY:
            time.sleep(GEMINI_RATE_LIMIT_DELAY)

            for attempt in range(2):
                try:
                    result = _gemini_call_direct(api_key, model, prompt)
                    logger.info(f"Gemini ok [{model}]: name={result.get('name', '?')!r}")
                    return result

                except Exception as e:
                    err = str(e)

                    # FIX 1: 503 server overloaded — wait 30s and retry
                    if '503' in err or 'UNAVAILABLE' in err or 'high demand' in err.lower():
                        if attempt == 0:
                            logger.warning(f"503 overloaded on {model} — waiting 30s...")
                            time.sleep(30)
                            continue
                        else:
                            logger.warning(f"503 persists on {model} — next model")
                            break

                    # 429 / quota exhausted — wait 65s and retry
                    elif '429' in err or 'RESOURCE_EXHAUSTED' in err:
                        if attempt == 0:
                            logger.warning(
                                f"Rate limit on {model} — waiting {QUOTA_WAIT_SECONDS}s..."
                            )
                            time.sleep(QUOTA_WAIT_SECONDS)
                            continue
                        else:
                            logger.warning(f"Rate limit persists on {model} — next model")
                            break

                    # FIX 2: Network error — wait 15s for recovery and retry
                    elif ('getaddrinfo' in err.lower() or 'eof' in err.lower()
                            or 'connection' in err.lower() or 'network' in err.lower()
                            or 'timeout' in err.lower()):
                        if attempt == 0:
                            logger.warning(
                                f"Network error on {model} — waiting {NETWORK_RETRY_WAIT}s: {err[:80]}"
                            )
                            time.sleep(NETWORK_RETRY_WAIT)
                            continue
                        else:
                            logger.warning(f"Network error persists on {model} — next model")
                            break

                    # Model not available
                    elif '404' in err or 'not found' in err.lower():
                        logger.debug(f"{model} not available — next model")
                        break

                    else:
                        logger.error(f"Gemini error [{model}]: {err[:150]}")
                        break

        if retry_cycle == 0:
            # FIX 4: All models tried and failed — wait 30s then try full cycle again
            logger.warning("All Gemini models failed — waiting 30s before retry cycle...")
            time.sleep(30)
        else:
            logger.warning("All Gemini models failed after retry — using regex only")

    return _empty_candidate()


# =============================================================================
# PUBLIC API
# =============================================================================

def extract_candidate_info(resume_text: str, api_key: str) -> dict | None:
    if not resume_text or not resume_text.strip():
        return None
    if resume_text.startswith('[Could not extract'):
        return None
    if not _is_likely_resume(resume_text):
        logger.info("Not a resume — skipping")
        return None

    regex_result  = _regex_extract(resume_text)
    gemini_result = _gemini_extract(resume_text, api_key)

    if not any(gemini_result.get(k) for k in gemini_result):
        logger.warning("Gemini returned nothing — regex only")
        merged = regex_result
    else:
        merged = {}
        for key in regex_result:
            gv = (gemini_result.get(key) or '').strip().strip('"\'')
            rv = (regex_result.get(key)  or '').strip()
            merged[key] = gv if gv else rv

    final = validate_and_sanitize(merged)
    logger.info(
        f"Extracted — name={final.get('name')!r} email={final.get('email')!r} "
        f"qual={final.get('qualification')!r} year={final.get('year_of_passout')!r} "
        f"loc={final.get('location')!r}"
    )
    return final


def _safe_parse_json(text: str) -> dict:
    text = re.sub(r'^```(?:json)?\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'\s*```$', '', text, flags=re.MULTILINE)
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                pass
    return {}


def _normalize_fields(data: dict) -> dict:
    def clean(val):
        if val is None or str(val).lower() in (
            'null', 'none', 'n/a', 'na', '-', '--', 'not mentioned',
            'not provided', 'not available', 'not specified', ''
        ):
            return ''
        return str(val).strip()

    topic = clean(data.get('internship_topic'))
    if topic:
        topic = topic.strip('"\'')

    return {
        'name':                  clean(data.get('candidate_name')),
        'email':                 clean(data.get('email')),
        'phone':                 clean(data.get('phone')),
        'location':              clean(data.get('location')),
        'qualification':         clean(data.get('qualification')),
        'year_of_passout':       clean(data.get('year_of_passout')),
        'internship_start_date': clean(data.get('internship_start_date')),
        'internship_end_date':   clean(data.get('internship_end_date')),
        'internship_topic':      topic,
        'work_experience':       clean(data.get('work_experience')),
    }


def _empty_candidate() -> dict:
    return {k: '' for k in [
        'name', 'email', 'phone', 'location', 'qualification',
        'year_of_passout', 'internship_start_date', 'internship_end_date',
        'internship_topic', 'work_experience'
    ]}