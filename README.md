# CampusFix AI — Complete Starter Project

A Flask-based campus complaint portal with student accounts, admin/staff roles, complaint tracking, category auto-detection, priority selection, optional GPS capture, photo uploads, repair-after photo, CSV reports, and optional email notifications.

## Run locally
1. Install Python 3.10 or newer.
2. Open a terminal in this folder.
3. Run `pip install -r requirements.txt`
4. Set an admin password before first run:
   - Windows PowerShell: `$env:ADMIN_PASSWORD="YourStrongPassword"`
   - macOS/Linux: `export ADMIN_PASSWORD="YourStrongPassword"`
5. Run `python app.py`
6. Open `http://127.0.0.1:5000`

## First login
Username: `admin`
Password: the value set in `ADMIN_PASSWORD`. If not set, the development fallback is `ChangeMe123!` — change it immediately.

## Deploy on Render
1. Upload this project to a GitHub repository.
2. In Render choose **New + → Blueprint** and select the repository containing `render.yaml`.
3. Set `ADMIN_PASSWORD` to a strong password in Render environment settings.
4. Deploy. Render will create a free web service.
5. Open the generated `onrender.com` URL.

## Features
- Student registration and login
- Admin and staff login; admin can create staff accounts at `/admin/create-staff`
- Submit and track complaints
- Rule-based category suggestion (not a trained AI model)
- Low/Medium/High priority
- Optional browser GPS capture (not yet restricted to a campus boundary)
- Complaint photo and repair-after photo
- Status updates and staff notes
- CSV export for staff/admin
- Optional SMTP email notifications

## Important limitations / production checklist
- GPS capture is optional and does **not** enforce a campus geofence yet. To enforce G.P. Purnea boundaries, add verified campus coordinates and radius.
- The category helper is keyword-based, not a hosted AI model.
- SQLite and local uploads are suitable for a demo. For reliable production hosting, use managed PostgreSQL and persistent object storage; free hosting filesystems may reset.
- Configure SMTP credentials to enable notifications.
- Use HTTPS, a strong SECRET_KEY and ADMIN_PASSWORD, backups, rate limiting, and a privacy notice before real campus-wide use.
- Do not commit `.env`, passwords, database files, or private student information to GitHub.


## Important: GitHub Pages vs Flask
The root `index.html` is a landing-page preview. The working complaint portal uses Python/Flask (`app.py`) and therefore must be deployed to a Python web host such as Render. GitHub stores the code; GitHub Pages alone cannot run the Flask backend, login, database, uploads, or dashboards. On Render, deploy this repository as a **Web Service / Blueprint**, not as a static site.
