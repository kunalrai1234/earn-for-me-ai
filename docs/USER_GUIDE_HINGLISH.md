# Earn for Me AI - Complete User Guide (Hindi / Hinglish)

Yeh guide aapko bina coding ya Antigravity khole apni **Earn for Me AI (Hybrid Autonomous Multi-Agent Freelancing Agency)** ko Windows laptop aur mobile phone se safely chalane ka poora tareeka batati hai.

---

## 1. First-Time Installation (Pehli Baar Setup Kaise Karein)

1. Project folder mein **`setup.bat`** par double-click karein.
2. Yeh script automatically:
   - Python `.venv` environment check/create karegi,
   - Zaroori packages (`fastapi`, `uvicorn`, `streamlit`, `apscheduler`, `pystray`, `keyring`, `openpyxl`, `pymupdf`, `playwright`, etc.) install karegi,
   - Local database (`data/agency.db`) aur folders (`data/deliverables`, `data/browser_profiles`, `logs`) taiyaar karegi,
   - Aapke Windows Desktop par **`Earn for Me AI`** shortcut (`Earn for Me AI.lnk`) banayegi.
3. Agar PWA dashboard rebuild karna ho toh `apps/dashboard` mein `npm run build` run kar sakte hain (pre-built `apps/dashboard/dist` pehle se ready hota hai).
4. Setup poora hone ke baad Antigravity open rakhne ki zaroorat nahi hai.

---

## 2. Daily Startup & System Tray (Rozana App Kaise Chalu Karein)

- Desktop par **`Earn for Me AI`** shortcut par double-click karein (ya `start_agency.bat` chalayein).
- System automatically:
  1. Check karta hai ki koi duplicate instance pehle se chal toh nahi raha (`data/agency.pid` + port lock).
  2. Background runner ko **Standby Mode** mein start karta hai.
  3. Windows System Tray (clock ke paas) mein **Earn for Me AI** icon add karta hai (menu: *Open Dashboard, Start Earning, Pause, Resume, Stop, Exit*).
  4. Browser mein responsive PWA dashboard **`http://127.0.0.1:8080`** kholta hai (agar PWA dist na ho toh fallback Streamlit `:8501` par khulta hai).
- **Standby Mode ka matlab:** App khulne par koi bid, client message, ya submission tab tak nahi hota jab tak aap **START EARNING** button ya command na dein.

---

## 3. First-Time Passcode, Mobile Control & Device Revocation

- Pehli baar `http://127.0.0.1:8080` kholne par **Application Settings / Auth** mein apna **Passcode** set karein (PBKDF2-HMAC hashed, plaintext save nahi hota).
- **Mobile Phone se Operate Karein (PWA):**
  - Same Wi-Fi / LAN ya private tunnel par mobile browser mein dashboard URL kholein aur **Install App (Add to Home Screen)** karein.
  - Expiring session tokens milte hain.
  - Agar phone kho jaye ya session band karna ho toh **Application Settings -> Active Devices** se ek click mein us device ko **Revoke** kar sakte hain.
  - Emergency ke liye top bar aur mobile mein hamesha **EMERGENCY STOP** button available rehta hai.

---

## 4. AI Providers, OmniRoute & Free-First Mode

- **AI Provider Settings** page par jake apna primary provider aur fallback chain set karein:
  - Local **OmniRoute** (`http://localhost:20128/v1`), Direct **Gemini API**, **OpenAI**, **Anthropic**, **OpenRouter**, **DeepSeek**, **Groq**, ya local **Ollama**.
  - Default target budget **INR 0 / month** (`Free-First` mode) hai: system bina explicit approval ke kisi paid provider ya paid resource par switch nahi karta.
- Saare API keys (`GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `SMTP_PASSWORD`, etc.) **Windows Credential Manager (`keyring`)** / Secret Store mein safely save hote hain — kabhi `.env` ya GitHub mein plaintext commit mat karein.

---

## 5. Chrome Browser Connection & Remote Browser Worker

- **Browser Control** page par 3 safe modes milte hain:
  1. **Chrome DevTools MCP (`chrome_mcp`):** `chrome://inspect/#remote-debugging` par authorized Chrome tab connect karne ke liye.
  2. **Playwright CDP (`playwright_cdp`):** Dedicated profile ke saath `http://127.0.0.1:9222` (strictly localhost-only).
  3. **Manual Handoff (`manual_handoff`):** Jahan website automation allow nahi karti ya CAPTCHA/OTP aata hai, wahan system ruk jata hai aur aapko manual action complete karne ke liye link/draft dikhata hai.
- Agar Cloud Worker koi browser task queue kare toh local laptop par **`start_browser_worker.bat`** chalayein (outbound-only queue polling; laptop ka port kabhi public internet par expose nahi hota).

---

## 6. Execution Modes (Local, Cloud, Hybrid, Free-First, Manual)

**Execution Environment Manager** page par mode chunein:
- **LOCAL ONLY:** Sab kuch aapke Windows laptop par chalta hai.
- **CLOUD ONLY:** Eligible tasks Cloud Run / Oracle worker par chalte hain (browser tasks tab tak `WAITING_FOR_LOCAL_WORKER` rehte hain jab tak laptop worker connect na ho).
- **HYBRID:** Local browser/files + Cloud discovery/analytics saath kaam karte hain.
- **FREE-FIRST:** Free resources ko priority deta hai aur paid actions ko rok deta hai.
- **MANUAL:** Har task ka environment aap khud choose karte hain.

---

## 7. Natural Language Command Centre (Hindi / Hinglish / English)

Dashboard ke **Executive Overview** ya **AI Agent Control Centre** mein seedha likhein:

| Command | System Kya Karega |
|---|---|
| `START EARNING` | Immediate job scan + 30-minute discovery loop start karega |
| `Mere liye Excel jobs dhundo.` | Legitimate platforms se Excel jobs scan aur score karega |
| `Meri profiles improve karo.` | Truthful profile completeness check aur improvement drafts banayega |
| `Mere portfolio ke liye sample projects banao.` | Watermarked `DEMO PROJECT` samples + QA report banayega |
| `Naya profitable skill develop karo.` | Skill Discovery -> Sandbox Build -> Level 4/5 Validation workflow chalayega |
| `Aaj ki actual earnings batao.` | Confirmed earnings vs pending vs estimated ledger dikhayega |
| `Stop all agents.` | Saare active cycles ko safely band karega |

---

## 8. Telegram Bot Commands (17 Commands + Signed Approval Links)

Sirf authorized `TELEGRAM_ALLOWED_USER_IDS` hi bot use kar sakte hain (unauthorized attempts audit log mein record hote hain):

| Command | Kaam |
|---|---|
| `/start` | Agency standby/welcome status |
| `/status` | Worker status, active tasks, health report |
| `/earn` | START EARNING operations shuru karein |
| `/pause` | Discovery/operations pause karein |
| `/resume` | Paused operations resume karein |
| `/stop` | Normal stop |
| `/jobs` | Top verified matching jobs |
| `/proposals` | Pending aur submitted proposals summary |
| `/pending` | Approvals + HMAC signed one-click approve/reject commands |
| `/projects` | Active aur completed client projects |
| `/skills` | Validated Skill Registry list |
| `/learn` | Idle-time skill development start karein |
| `/portfolio` | Generated `DEMO PROJECT` portfolio gallery summary |
| `/earnings` | Confirmed, pending, aur expenses ledger |
| `/workers` | Local, Cloud Run, Oracle worker health & heartbeats |
| `/report` | Daily earnings & activity report |
| `/emergency` | Instant EMERGENCY STOP |

- **Signed Approval Protection:** Har Telegram approval link aur `/approve <id> <hash_prefix>` command HMAC signature + content SHA-256 hash se bandha hota hai. Agar content badla gaya toh approval automatically reject ho jata hai.
- **Privacy Redaction:** Telegram aur Email alerts mein client emails, phone numbers, ya API keys automatic `[REDACTED]` kar diye jate hain.

---

## 9. Dashboard ke 21 Sections (Short Overview)

1. Executive Overview | 2. AI Agent Control Centre | 3. Execution Environment Manager | 4. Job Discovery | 5. Proposal Manager | 6. Client Messages | 7. Platform Accounts | 8. Profile Management | 9. Portfolio Gallery | 10. Skill Development Centre | 11. Active Projects | 12. Completed Projects | 13. Quality Reports | 14. Earnings and Expenses | 15. Approval Centre | 16. AI Provider Settings | 17. Browser Control | 18. Cloud Deployment | 19. Notifications | 20. Security and Audit Logs | 21. Application Settings.

---

## 10. Troubleshooting & Safe Shutdown

- **System Check (`diagnostics.bat`):** Double-click karein — Python, FastAPI/PWA dist (`apps/dashboard/dist`), packages, DB, ports (`8080`/`8501`), aur Credential Manager keys verify karta hai.
- **Restart (`restart_agency.bat`):** Stuck process clean karke wapas standby mein launch karta hai.
- **Update (`update_agency.bat`):** Dependencies aur schema validate karta hai.
- **Safe Shutdown:** System Tray mein **Earn for Me AI** icon -> **Exit**, ya project folder mein **`stop_agency.bat`** double-click karein. Isse background scheduler aur dashboard cleanly band ho jate hain aur checkpoints save rehte hain.
