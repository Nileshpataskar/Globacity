# GlobaCity

Gated-community platform (MyGate-style): residents approve visitors, pay bills and raise complaints; guards run the
gate; management runs everything from a web dashboard. Country-independent: currency, phone code, timezone, tax and
payment gateway come from the community's country. Current sales focus: Dubai / UAE.

User-facing docs: [README.md](README.md) (overview, local run), [DEPLOY.md](DEPLOY.md) (hosting),
[backend/README.md](backend/README.md) (API areas, demo logins, data model), [admin/README.md](admin/README.md).

## Layout

| Path | What | Stack |
|---|---|---|
| `lib/` | Resident app; also hosts the mobile management area (`lib/features/manage/`) | Flutter, Riverpod, go_router, dio |
| `guard_app/` | Guard app; depends on the root package (`path: ../`), entry `lib/guard_entry.dart` | Flutter |
| `admin/` | Admin dashboard | React 18 + Vite 5, react-router (HashRouter), lucide-react. No UI library, no ESLint config |
| `backend/` | API | Django 5.2, DRF, Channels, PostgreSQL, Redis, drf-spectacular |
| `.github/workflows/` | `app-distribution.yml` (tester APKs to Firebase App Distribution), `data-retention.yml` (daily job) | |

Backend apps (`backend/apps/`): accounts, audit, communities, core, engagement, finance, gate, helpdesk, household,
locations, messaging, notifications.

## Commands

```bash
# Backend (Docker; container name globacity-web-1)
cd backend && docker compose up -d --build
docker exec globacity-web-1 python manage.py test --noinput
docker exec globacity-web-1 python manage.py makemigrations
docker compose logs -f web            # OTP codes appear here

# Dashboard: http://localhost:5180 (strictPort, set in vite.config.js)
cd admin && npm run dev
cd admin && npm run build             # use as the check; there is no linter

# Flutter
flutter analyze && (cd guard_app && flutter analyze)
flutter run --dart-define=API_URL=http://10.0.2.2:8000
```

Known: 3 tests in `test/app_test.dart` fail on main already (not caused by recent work).

Seed data (local DB only): `seed_demo`, `seed_india`, `seed_amal` (Dubai demo "Amal Community"; `--remove` undoes it;
dates are fixed at load time, so reload before a demo). `bootstrap` creates the admin login.

## Hosting and deploy

Push to `main` deploys everything: API on Render (https://globacity-api.onrender.com, migrations run on start, free
plan sleeps after 15 min), dashboard on Vercel (https://globacity-admin.vercel.app, root `admin/`), DB on Neon,
Android tester builds via GitHub Actions to Firebase App Distribution (group "testers"). The workflow caches Gradle
and retries builds because Maven Central rate-limits (HTTP 429).

## Rules

- Commit or push only when the user asks. They often commit themselves from VS Code.
- Never commit `backend/.env`, `backups/`, keystores, `key.properties` or service-account JSON. The signing key and
  Firebase service-account key live in `~/globacity-signing/` (outside git).
- Never write the Neon connection string or any password into committed files. Never run seeds or destructive
  commands against Neon; seeds are for the local Docker DB.
- Free tools only unless the user approves spend.
- Writing style for UI text and replies: plain English, no emojis, no em dashes.
- Don't guess APIs, versions or package names; verify in code or docs.

## Backend conventions

- Every model extends `apps.core.models.BaseModel` (UUID pk, `created_at`, `updated_at`).
- Hierarchy: Country > City > Community > Tower > Unit > Membership (owner / tenant / family, needs approval).
  Occupancy rules (approve, move out, ownership transfer, request join) live in `apps/communities/occupancy.py`.
- Management endpoints use `ManageViewSet` from `apps/core/scoping.py`: it scopes querysets to communities and
  towers the caller manages (`community_lookup`, `tower_lookup`) and checks writes in `assert_can_manage`.
  It also provides `bulk-delete`.
- Roles: platform admins are `is_staff` users; community roles are `StaffMember` rows (admin, manager, guard,
  finance, auditor, board, ...). See `apps/core/permissions.py`.
- Pagination `StandardPagination`; `OrderingFilter` is a default backend (the audit viewset orders manually).
- Invoices snapshot currency and tax rate at issue time; amounts are rounded to the currency's decimals.
- Payment gateways are pluggable per country in `apps/finance/gateways.py` (`mock` works; `NoqodiGateway` is a stub).
- World countries and cities come from the bundled `apps/locations/data/geo.json.gz` (built by
  `manage.py build_geo_data`); `Country` / `City` rows are created on first use (`apps/locations/geo.py`).
- Audit log (`apps/audit`) records every write and login through middleware; tamper-evident hash chain.
- Phones are stored in E.164 and validated by `apps/accounts/phone.py` against the country's length.

## Dashboard conventions (`admin/src`)

- Most pages are declarative specs in `resources.js` (columns, filters, form fields, actions) rendered by
  `components/ResourcePage.jsx`. Add a page there before writing a custom component.
- Shared components; reuse them instead of re-implementing:
  - `DataTable.jsx`: every grid. Sorting, pagination (page size saved in localStorage), selection, expandable
    rows, server mode for API-sorted lists.
  - `ConfirmDialog.jsx`: `await confirmDialog({title, message, confirmLabel, tone})`. Never use `window.confirm`.
  - `Form.jsx` field types include `ref`, `refMulti`, `choice`, `phone` (uses `PhoneInput.jsx`), `place`
    (uses `PlacePicker.jsx`).
  - `PhoneInput.jsx`: country picker plus local digits, value is E.164; `phoneProblem()` for validation.
- `useSession()` (`session.jsx`) gives the selected community, the community list, the user and `notify()`.
- Page headers are sticky; empty states point at the header button instead of repeating it.
- Building designer (`BuildingDesigner.jsx`): flats only (lifts / stairs / ducts were removed on purpose). For an
  existing tower it shows existing flats read-only with occupancy and status.

## Mobile conventions

- Login asks "Resident" or "Community admin" (`SignInAs` in `lib/data/api/token_store.dart`, kept after logout);
  routing after sign-in is in `lib/features/auth/auth_flow.dart` (`goAfterSignIn`, `switchAppTo`).
- Mobile management screens use the generic `ResourceSpec` / `FieldSpec` kit in `lib/features/manage/`.

## Status and roadmap

Done: compliance phase 1 (audit log, admin TOTP 2FA, device sessions, finance / auditor / board roles, PDPL
export / delete / consent, retention job, VAT TRN on invoices, legal pages).

Not done: FCM push (gate alert does not ring when the app is fully closed), real SMS (OTP shown in app via
`OTP_SHOW_CODE`), Arabic RTL, SSO / UAE PASS, UAE hosting, SOC 2.

Mollak / Noqodi (Dubai): waiting on a UAE client with a RERA licence. Access is via the DLD API Gateway (run by
ERES) and needs a RERA-licensed owners-association management company, FTA-accredited accounting software and a
Dubai trade licence. Agreed design when it starts:
- Mollak is the source of buildings, units, owners and service-charge invoices; Noqodi only takes payment.
  Tenants, family, staff, visitors and everything else stay in GlobaCity.
- Pluggable per community: a "register" provider (local / mollak) plus a payment gateway override, so other
  countries plug in their own register.
- Synced rows stay in the same tables with `source` and `external_id`, and register-owned fields are read-only
  in the app.
Do not show Mollak / Noqodi / Arabic as working in demos; they go on a roadmap slide only.
