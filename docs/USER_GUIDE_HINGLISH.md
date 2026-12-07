# AI Freelancing Agency - Aasaan User Guide (Hindi / Hinglish)

Yeh guide aapko bina coding ya Antigravity khole apni **Local Autonomous AI Freelancing Agency** ko Windows laptop par chalane ka poora aasaan tareeka batati hai.

---

## 1. First-Time Installation (Pehli Baar Setup Kaise Karein)

1. Project folder mein **`setup.bat`** par double-click karein.
2. Yeh script automatically:
   - Python `.venv` environment check/create karegi,
   - Zaroori packages (`streamlit`, `apscheduler`, `pystray`, `keyring`, `openpyxl`, `pymupdf`, etc.) install karegi,
   - Local SQLite database (`data/agency.db`) aur folders taiyaar karegi,
   - Aapke Windows Desktop par **`AI Freelancing Agency`** shortcut banayegi.
3. Setup poora hone ke baad aapko baar-baar Antigravity ya terminal kholne ki zaroorat nahi hai.

---

## 2. Daily Startup (Rozana App Kaise Chalu Karein)

- Apne Desktop par **`AI Freelancing Agency`** shortcut par double-click karein (ya `start_agency.bat` chalayein).
- System automatically:
  1. Check karta hai ki koi duplicate instance pehle se chal toh nahi raha (`data/agency.pid`).
  2. Background runner ko **Standby Mode** mein start karta hai.
  3. Windows System Tray (clock ke paas) mein **AI Agency** icon add karta hai.
  4. Browser mein local dashboard (`http://127.0.0.1:8501`) kholta hai.
- **Standby Mode ka matlab:** App khulne par turant koi bid, message ya job submission nahi karti jab tak aap **"Start Earning"** button ya command na dein.

---

## 3. First-Time Setup Wizard & Settings Kaise Bharein

Dashboard ke **Settings** tab mein jayein aur apni asli details bharein:

1. **Personal & Profile Information:** Asli naam, location, professional headline, hourly rate, aur sirf wahi skills jo aapke paas sach mein hain.
2. **Secure Credentials (Windows Credential Manager):**
   - `GEMINI_API_KEY` (AI reasoning ke liye)
   - `TELEGRAM_BOT_TOKEN` aur `TELEGRAM_CHAT_ID` (phone/desktop alerts ke liye)
   - `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` (email alerts ke liye)
   - Yeh saare keys code ya plain files mein nahi balki **Windows Credential Manager (`keyring`)** mein safely save hote hain.
3. **Budget & Safety Controls:**
   - Daily/Monthly API budget limit set karein.
   - Browser human-like speed limits aur approval rules check karein.
4. **Windows Startup Option:** Agar aap chahte hain ki laptop on hote hi agency standby mein chale, toh **"Start AI Agency automatically on Windows login"** checkbox enable karein.

---

## 4. Natural Language Commands (Hindi / Hinglish / English)

Dashboard ke **Overview** ya **AI Agents** tab mein command box hai. Aap aam bhasha mein commands likh sakte hain:

| Command (Jo Aap Likh Sakte Hain) | System Kya Karega |
|---|---|
| `Start earning.` | 30-minute autonomous loop aur job discovery start karega |
| `Mere liye jobs dhundo.` | Genuine freelance platforms par matching jobs scan karega |
| `Meri profiles update karo.` | Real skills aur portfolio ke hisaab se profile draft check karega |
| `Naya skill develop karo.` | Demand ke hisaab se naye marketable skills research/build/test karega |
| `Mere portfolio ke liye examples banao.` | Genuine `DEMO PROJECT` portfolio samples taiyaar karega |
| `Mere pending projects complete karo.` | Active awarded projects ke deliverables execute aur verify karega |
| `Show my earnings.` | Real SQLite earnings aur pending balances dikhayega (zero fake numbers) |
| `Stop all operations.` | Saare scheduled cycles ko safely rok dega |

---

## 5. Approvals & Safety Rules (Sab Kuch Aapke Control Mein)

- **No Fake Claims:** System kabhi fake experience, jhoote client claims, ya random numbers nahi dikhata. Portfolio samples par saaf **`DEMO PROJECT`** label hota hai.
- **Approvals Tab:**
  - Naye proposals bhejne se pehle,
  - Naye account/profile apply karne se pehle,
  - Client ko final deliverables submit karne se pehle,
  - Aapko **Approvals** tab aur Telegram/Email par notification milta hai. Aap **Approve** ya **Reject** kar sakte hain.
- **Crash / Laptop Restart Recovery:**
  - Agar kaam ke beech laptop band ya restart ho jaye, toh next startup par system `worker_checkpoints` aur `task_queue` check karta hai.
  - External actions (`submit_proposal`, `send_message`, `finalize_delivery`) ko automatically dubara repeat **nahi** karta — unhein manual reconciliation ke liye mark karta hai taaki duplicate bid ya message na jaye.

---

## 6. 15 Dashboard Tabs (Short Overview)

1. **Overview**: Standby/Running status, Start/Pause/Resume/Stop buttons, Hindi/Hinglish command centre, live metrics.
2. **AI Agents**: 11 agents (`MainManagerAgent` + 10 specialized agents) ka status aur direct command runner.
3. **Job Discovery**: Discovered jobs, match score, platform fees aur legitimacy check.
4. **Proposals**: Generated proposals aur unka approval/submission status.
5. **Client Messages**: Client replies aur response drafts.
6. **Platform Accounts**: Verified platforms aur account status.
7. **Profile Management**: Real profile fields, bio aur skill tags.
8. **Portfolio**: Generated `DEMO PROJECT` samples aur deliverables path.
9. **Skill Development**: Self-learning skills registry, gaps aur validation status.
10. **Active Projects**: Awarded/running client projects.
11. **Completed Projects**: Verified & delivered projects.
12. **Earnings**: Confirmed payments aur expenses ledger.
13. **Approvals**: Pending human approvals (One-click Approve / Reject).
14. **Settings**: First-Time Setup Wizard, Windows Credential Manager keys, Windows startup toggle, notification preferences.
15. **Activity Logs**: Real audit logs, notifications log, aur errors.

---

## 7. Troubleshooting (`diagnostics.bat`) & Update

- **App start nahi ho rahi ya error aa raha hai?**
  - `diagnostics.bat` par double-click karein. Yeh Python, packages, `dashboard/app.py` syntax, SQLite database aur API key setup check karke report dega.
- **App atak gayi hai?**
  - `restart_agency.bat` chalayein — yeh purani process ko band karke clean startup karega.
- **Dependencies update karni hain?**
  - `update_agency.bat` chalayein.

---

## 8. Safe Shutdown (App Safely Band Kaise Karein)

1. **Best Tareeka:** Windows System Tray mein **AI Agency** icon par right-click karein aur **Exit** (ya pehle **Stop**) dabayein.
2. **Alternate Tareeka:** Project folder mein **`stop_agency.bat`** par double-click karein.
3. Isse background scheduler aur local Streamlit dashboard dono cleanly band ho jate hain aur `data/agency.pid` remove ho jata hai.
