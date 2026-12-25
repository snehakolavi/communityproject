# Government School Asset Monitoring System

A Flask + SQLite web and standalone desktop application for tracking government school infrastructure, inventory assets, maintenance workflows, and photo-verified public complaints with Role-Based Access Control (RBAC).

## Features
- **Animated Forest-Lime UI & Role Slider:** Interactive 5-role access cards (`State Admin`, `District Officer`, `Headmaster`, `Teacher`, `Maintenance Staff`) with role-verified login.
- **Public Complaint Submission (`/public-report`):** No-login citizen issue reporting with image magic-byte validation (`PNG`, `JPG`, `JPEG`, `WEBP`, max 5 MB).
- **Full CRUD & Workflows:** Schools directory, Asset inventory, Maintenance status tracking (`Pending` → `In Progress` → `Completed`) with priority levels, and Complaint verification with one-click maintenance ticket creation.
- **Security & Governance:** Werkzeug password hashing, per-session CSRF tokens, `HttpOnly`/`SameSite=Lax` cookies, security headers, user/role management (`/users`), and audit logging (`/audit`).
- **Desktop App & PWA Support:** Includes `desktop_app.py` (native window via PyWebView + PyInstaller) and `manifest.json` + `sw.js`.

## Demo Staff Accounts
All seeded demo accounts use password `demo123`:

| Username | Role | Permissions |
|---|---|---|
| `admin` | State Admin | Full access (Schools, Assets, Maintenance, Verification, Users & Roles, Audit Log) |
| `district` | District Officer | Schools/Assets/Maintenance CRUD, Complaint Verification, Audit Log |
| `headmaster` | Headmaster | Schools (View/Add/Edit), Assets CRUD, Maintenance (Add/Edit/Status) |
| `teacher` | Teacher | Assets (View-only), Maintenance (View/Report Issue) |
| `staff` | Maintenance Staff | Maintenance (View & Update Status/Resolution Notes) |

## Quick Start (Web App)
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python app.py
```
Open `http://127.0.0.1:5000` in your browser.

## Run Tests
```bash
python -m unittest discover -s tests -v
```

## Build Standalone Windows Desktop App (`.exe`)
```bash
pip install -r requirements-desktop.txt
pyinstaller --noconfirm --clean --onefile --noconsole --icon=static/img/app_icon.ico --name=SchoolAssetApp --add-data "templates;templates" --add-data "static;static" desktop_app.py
```

## Production Deployment
1. Copy `.env.example` to `.env` and set a strong `SECRET_KEY`.
2. Run with Waitress (Windows) or Gunicorn (Linux / Render / Railway via `Procfile`):
```bash
python wsgi.py
# or
gunicorn -w 4 -b 0.0.0.0:5000 wsgi:app
```
