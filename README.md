# GlobaCity

One system for gated communities: **residents** approve visitors, pay bills and raise complaints, **guards** run
the gate, and **management** runs everything from a web dashboard. It works in any country: currency, phone code,
timezone and tax come from each community's settings.

## Links

| What | Link |
|---|---|
| Admin dashboard | https://globacity-admin.vercel.app |
| API docs | https://globacity-api.onrender.com/api/docs/ |
| Android apps | Testers: Firebase App Tester (invite by email). Team: latest APKs under **Actions → Tester builds → Artifacts** |

The free server sleeps after 15 minutes idle; the first request then takes about a minute.

## What's inside

| App | Main features |
|---|---|
| **GlobaCity** (residents) | Visitor at the gate rings like a call (allow / decline / leave at gate), QR guest passes, bills with VAT tax invoices, help desk with photos, notices, events, polls, directory, household, several flats |
| **GlobaCity Guard** | Scan QR passes, walk-ins, ask residents for approval, check in / out, duty shifts and shift log |
| **Admin dashboard** | Communities, towers, quick-add flats with building plan, approvals, guards, bills, notices, events, polls, complaints, tower admins |

**Security and privacy (UAE PDPL):** audit log of every change and login (tamper-evident, CSV export with
checksum), two-factor sign-in for admins, signed-in devices, read-only auditor and board roles, finance role,
owners-only votes, consent at sign-up, opt-in directory, download my data, delete my account, automatic removal of
old visitor details.

## Sample logins

OTP codes are shown in the app (no SMS provider yet), so use test data only.

| Role | Phone |
|---|---|
| Resident (B Wing · B-402) | +91 90000 49515 |
| Guard | +91 90000 74470 |

## How changes go live

Push to `main` and everything deploys itself:

| Part | Where | Notes |
|---|---|---|
| API | Render | Migrations run on start |
| Admin dashboard | Vercel | |
| Phone apps | GitHub Actions → Firebase App Distribution | Only when app code changes; testers get an **Update** in App Tester. Manual run: **Actions → Tester builds → Run workflow** |

Apps are signed with the release key in `~/globacity-signing/` (not in git; keep a backup). GitHub secrets:
`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `FIREBASE_SERVICE_ACCOUNT`.

## Run locally

Needs Docker, Flutter and Node.js 18+.

```bash
# API on http://localhost:8000
cd backend && cp .env.example .env && docker compose up -d --build
docker compose exec web python manage.py bootstrap      # admin login (first time)
docker compose exec web python manage.py seed_india     # optional Indian sample data
docker compose exec web python manage.py seed_amal      # optional Dubai demo "Amal Community"

# Admin dashboard on http://localhost:5180
cd admin && npm install && npm run dev

# Phone apps on an emulator (real phone: adb reverse tcp:8000 tcp:8000, then API_URL=http://localhost:8000)
flutter run --dart-define=API_URL=http://10.0.2.2:8000
cd guard_app && flutter run --dart-define=API_URL=http://10.0.2.2:8000
```

Tests: `docker compose exec web python manage.py test`

## Project layout

```
lib/        Resident app (Flutter)
guard_app/  Guard app (Flutter, reuses lib/)
admin/      Admin dashboard (React + Vite)
backend/    API (Django REST, Channels, PostgreSQL)
.github/    Tester builds and daily data-retention job
```

Hosting setup: [DEPLOY.md](DEPLOY.md).

## Known limits

- The gate alert rings while the app is open or in the background, not when it is fully closed (needs Firebase Cloud Messaging).
- OTP is shown in the app instead of sent by SMS.
- Photos on the free server are wiped on each redeploy.
- Not yet: Mollak / Noqodi, Arabic, UAE hosting.
