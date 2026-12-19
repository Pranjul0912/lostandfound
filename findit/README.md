# FindIt — Smart Campus Lost & Found and Recovery Management System

FindIt is a multi-campus Django 5.2 LTS web application connecting students, faculty, staff, guests, Administrative Office (AO) officers, Campus Security officers, and System Administrators through an end-to-end lost, found, verification, CCTV escalation, and dual-confirmed handover workflow.

---

## Key Capabilities & Portals

1. **Campus Member Portal (`USER`)**
   - Public registration strictly enforces `USER` role (Student, Faculty, Staff, Guest) with campus verification requests.
   - Report Lost Items (with automatic distribution to every active AO office in the same campus and a 24-hour deadline).
   - Report Found Items (with finder contact privacy protection).
   - Browse & filter Found Items catalog, inspect weighted Smart Matches, submit Ownership Claims with private evidence, request Private Messaging after contact request acceptance, request manual CCTV Investigations once AO checks expire unresolved, and complete dual-party Handover Confirmations.
2. **AO Officer Portal (`AO_OFFICER`)**
   - Strictly isolated per AO office and campus; officers cannot respond on behalf of another office.
   - View assigned reports, 24-hour deadlines, item images, and submit independent responses (`Found`, `Not Found`, `More Information Required`).
3. **Security Officer Portal (`SECURITY_OFFICER`)**
   - Strictly isolated per Security Office and campus.
   - Review manual CCTV investigation requests, accept or reject with a mandatory reason, record progress updates, and record official findings without exposing footage publicly.
4. **Admin Portal (`ADMIN`)**
   - Live database KPIs and Chart.js analytics, user & privileged role provisioning, campus/office/category/location management, dispute resolution, immutable audit logs, and CSV export.

---

## Windows PowerShell Setup Guide (Step-by-Step)

### 1. Prerequisites
- Install **Python 3.11 or 3.12+** from [python.org](https://www.python.org/downloads/) (check **"Add Python to PATH"** during installation).
- *(For PostgreSQL primary database)* Install **PostgreSQL 15+** from [postgresql.org](https://www.postgresql.org/download/windows/) and remember your `postgres` superuser password.

### 2. Extract the Project
Extract `FindIt-Django-FullStack.zip` and open **Windows PowerShell** inside the `findit` folder:

```powershell
cd path\to\findit
```

### 3. Create Virtual Environment & Install Dependencies
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> If PowerShell blocks script activation, run once:
> `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`

### 4. Configure Environment Variables
Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

#### Option A: PostgreSQL Setup (Recommended Primary Database)
Open PostgreSQL (`psql -U postgres`) and create the database and user:

```sql
CREATE DATABASE findit_db;
CREATE USER findit_user WITH PASSWORD 'ChooseAStrongPassword123!';
ALTER ROLE findit_user SET client_encoding TO 'utf8';
ALTER ROLE findit_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE findit_user SET timezone TO 'UTC';
GRANT ALL PRIVILEGES ON DATABASE findit_db TO findit_user;
\c findit_db
GRANT ALL ON SCHEMA public TO findit_user;
```

Then edit `.env`:
```env
DJANGO_SETTINGS_MODULE=config.settings.development
SECRET_KEY=replace-with-long-random-secret-key
DEBUG=True
DB_ENGINE=postgresql
POSTGRES_DB=findit_db
POSTGRES_USER=findit_user
POSTGRES_PASSWORD=ChooseAStrongPassword123!
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
```

#### Option B: SQLite Quick-Start Fallback
Keep `DB_ENGINE=sqlite3` in `.env` (no external database service required).

### 5. Run Checks, Migrations, Demo Seed & Superuser
```powershell
python manage.py check
python manage.py makemigrations
python manage.py migrate
python manage.py seed_demo_data
python manage.py createsuperuser
```

When running `python manage.py seed_demo_data`, you can supply a password via the `FINDIT_DEMO_PASSWORD` environment variable, `--password`, or the interactive prompt.

### 6. Run Automated Test Suite
```powershell
python manage.py test
```

### 7. Start the Development Server
```powershell
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser.

---

## Seeded Demo Accounts

| Portal | Username | Campus | Notes |
| --- | --- | --- | --- |
| Admin Portal | `campus_admin` | NEC | Full multi-campus admin & Django Admin |
| Campus Member | `student_nec` | NEC | Has active lost report (`LST-2026-DEMO01`) and expired AO report eligible for CCTV (`LST-2026-DEMO02`) |
| Campus Member (Finder) | `faculty_nec` | NEC | Finder of `FND-2026-DEMO01` & `FND-2026-DEMO02` |
| Campus Member | `student_cas` | CAS | Isolated in Central Arts & Sciences Campus |
| AO Officer (Block A) | `ao_nec_blocka` | NEC | Assigned to `NEC-AO-A` |
| AO Officer (Library) | `ao_nec_library` | NEC | Assigned to `NEC-AO-LIB` |
| AO Officer (Humanities) | `ao_cas_hum` | CAS | Assigned to `CAS-AO-HUM` |
| Security Officer | `security_nec` | NEC | Assigned to `NEC-SEC-01` |
| Security Officer | `security_cas` | CAS | Assigned to `CAS-SEC-01` |

Use the password you supplied to `seed_demo_data`.

---

## Background 24-Hour Deadline Expiry Command
In addition to server-side on-access expiry checks, schedule this command periodically via Windows Task Scheduler, cron, or Celery Beat:

```powershell
python manage.py expire_ao_assignments
```

---

## Production Deployment Checklist
1. Set `DJANGO_SETTINGS_MODULE=config.settings.production` and `DEBUG=False`.
2. Provide a cryptographically strong `SECRET_KEY`, `ALLOWED_HOSTS`, and `CSRF_TRUSTED_ORIGINS`.
3. Configure PostgreSQL (`DB_ENGINE=postgresql`) and persistent private storage for `MEDIA_ROOT` (never serve `private_media/` as static files).
4. Run `python manage.py collectstatic --noinput` and serve with Gunicorn behind HTTPS/Nginx (`gunicorn config.wsgi:application --bind 0.0.0.0:8000`).

---

## Troubleshooting
- **`psycopg` connection refused**: Ensure the PostgreSQL Windows service is running (`services.msc` -> `postgresql-x64-*`) and credentials in `.env` match.
- **Port already in use**: Run `python manage.py runserver 8080`.
- **Static CSS missing in production**: Run `python manage.py collectstatic --noinput` and verify WhiteNoise middleware is enabled.
