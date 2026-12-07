# Local & Cloud Setup Guide

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install --no-deps -e .
```

Copy `.env.example` to `.env`, set `GEMINI_API_KEY` (optional offline fallback works without it), initialize your real freelancer profile:

```powershell
python scripts/create_admin.py --profile-json path\to\profile.json --telegram-admin-id 123456789
python -m freelancing_agency "START EARNING" --sandbox-samples
streamlit run dashboard/app.py
```
