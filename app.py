import os, sqlite3, secrets, csv, io, smtplib, re, base64, math, json
import psycopg
from psycopg.rows import dict_row
import urllib.request as urlrequest
import urllib.parse as urlparse
from datetime import datetime
from functools import wraps
from email.message import EmailMessage
from flask import Flask, request, redirect, url_for, session, flash, render_template, render_template_string, send_from_directory, Response, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "campusfix.db")
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
UPLOAD_DIR = os.path.join(APP_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-before-deploying")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

@app.route("/manifest.webmanifest")
def pwa_manifest():
    return send_from_directory(os.path.join(APP_DIR, "static"), "manifest.webmanifest", mimetype="application/manifest+json")

@app.route("/pwa-icon-192.png")
def pwa_icon_192():
    path = os.path.join(APP_DIR, "static", "campusfix-icon-192.png.b64")
    with open(path, "r", encoding="ascii") as icon_file:
        return Response(base64.b64decode(icon_file.read()), mimetype="image/png", headers={"Cache-Control": "public, max-age=86400"})

@app.route("/pwa-icon-512.png")
def pwa_icon_512():
    path = os.path.join(APP_DIR, "static", "campusfix-icon-512.png.b64")
    with open(path, "r", encoding="ascii") as icon_file:
        return Response(base64.b64decode(icon_file.read()), mimetype="image/png", headers={"Cache-Control": "public, max-age=86400"})

@app.route("/service-worker.js")
def pwa_service_worker():
    response = send_from_directory(os.path.join(APP_DIR, "static"), "service-worker.js", mimetype="application/javascript")
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response

@app.after_request
def add_pwa_tags(response):
    if response.mimetype == "text/html":
        html = response.get_data(as_text=True)
        head = '<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#071b50"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="CampusFix AI"><link rel="icon" type="image/svg+xml" href="/static/campusfix-icon.svg"><link rel="apple-touch-icon" href="/static/campusfix-icon.svg">'
        script = """<script>
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/service-worker.js', {scope:'/'}).catch(err => console.warn('CampusFix offline support:', err)));
}
let installPrompt = null;
function campusfixStandalone() {
  return window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
}
function showCampusFixInstallButton() {
  if (campusfixStandalone() || document.getElementById('campusfix-install-btn')) return;
  const btn = document.createElement('button');
  btn.id = 'campusfix-install-btn'; btn.type = 'button'; btn.textContent = '📲 Install CampusFix App';
  btn.setAttribute('aria-label','Install CampusFix on this phone');
  btn.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:9999;background:#1769e8;color:white;border:0;border-radius:28px;padding:13px 18px;font-weight:700;box-shadow:0 5px 20px #0003;cursor:pointer;font-size:14px';
  btn.addEventListener('click', async () => {
    if (installPrompt) {
      installPrompt.prompt();
      const choice = await installPrompt.userChoice;
      installPrompt = null;
      if (choice && choice.outcome === 'accepted') btn.remove();
      else btn.textContent = '📲 Install CampusFix App';
      return;
    }
    alert('Android में CampusFix install करने के लिए:\\n1. Chrome में ऊपर दाईं ओर ⋮ दबाएँ।\\n2. “Install app” या “Add to Home screen” चुनें।\\n3. Install / Add दबाएँ।\\n\\nअगर विकल्प नहीं दिखे तो Chrome अपडेट करें और वेबसाइट को Chrome में खोलें।');
  });
  document.body.appendChild(btn);
}
window.addEventListener('beforeinstallprompt', event => {
  event.preventDefault(); installPrompt = event;
  showCampusFixInstallButton();
});
window.addEventListener('appinstalled', () => {
  const btn=document.getElementById('campusfix-install-btn'); if(btn) btn.remove();
});
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', showCampusFixInstallButton);
else showCampusFixInstallButton();
</script>"""
        if "</head>" in html: html = html.replace("</head>", head + "</head>", 1)
        notify_script = """<script>
(function(){
  if(!document.body || document.getElementById('cf-notify-control')) return;
  const key='cf-notify-cursor-session';
  const btn=document.createElement('button'); btn.id='cf-notify-control'; btn.type='button';
  btn.textContent='🔔 Enable notifications';
  btn.style.cssText='position:fixed;left:14px;bottom:14px;z-index:9998;background:#10285b;color:#fff;border:0;border-radius:24px;padding:11px 15px;font-weight:700;box-shadow:0 4px 16px #0003;cursor:pointer';
  document.body.appendChild(btn);
  const toast=document.createElement('div'); toast.setAttribute('role','status');
  toast.style.cssText='display:none;position:fixed;left:14px;bottom:66px;z-index:9999;max-width:min(360px,calc(100vw - 28px));background:#fff;color:#10224d;border:1px solid #cbd8ee;border-radius:12px;padding:13px 16px;box-shadow:0 8px 28px #0002;font:14px Arial';
  document.body.appendChild(toast);
  let cursor=localStorage.getItem(key);
  async function poll(){
    try{
      if(cursor===null){const b=await fetch('/api/notifications?bootstrap=1',{cache:'no-store'});if(!b.ok)return;const d=await b.json();cursor=String(d.latest_id||0);localStorage.setItem(key,cursor);return;}
      const r=await fetch('/api/notifications?after='+encodeURIComponent(cursor),{cache:'no-store'});
      if(!r.ok)return;const d=await r.json();
      for(const n of d.notifications||[]){
        cursor=String(n.id);localStorage.setItem(key,cursor);
        toast.textContent=n.title+' — '+n.body+' (खोलने के लिए क्लिक करें)';
        toast.style.display='block';toast.onclick=()=>location.href=n.target_url;
        if('Notification' in window && Notification.permission==='granted'){try{new Notification(n.title,{body:n.body,icon:'/pwa-icon-192.png'}).onclick=()=>location.href=n.target_url;}catch(e){}}
        setTimeout(()=>{toast.style.display='none';},9000);
      }
    }catch(e){}
  }
  btn.addEventListener('click',async()=>{
    if(!('Notification' in window)){btn.textContent='Browser notification supported नहीं';return;}
    const p=await Notification.requestPermission();
    btn.textContent=p==='granted'?'🔔 Notifications ON':(p==='denied'?'Notifications blocked':'Notifications अनुमति नहीं मिली');
    if(p==='granted')poll();
  });
  poll();setInterval(poll,15000);
  if('Notification' in window && Notification.permission==='granted')btn.textContent='🔔 Notifications ON';
})();
</script>""";
        if "</body>" in html: html = html.replace("</body>", script + notify_script + "</body>", 1)
        response.set_data(html)
    return response

ALLOWED = {"png", "jpg", "jpeg", "webp"}
CAMPUS_LAT = 25.7605379
CAMPUS_LON = 87.4672877
CAMPUS_RADIUS_METERS = 250

def campus_distance_m(lat, lon):
    radius = 6371000
    p1, p2 = math.radians(float(lat)), math.radians(CAMPUS_LAT)
    dp = math.radians(CAMPUS_LAT - float(lat))
    dl = math.radians(CAMPUS_LON - float(lon))
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1, math.sqrt(a)))

CATEGORIES = ["Electrical", "Water", "Cleanliness", "Classroom", "Furniture", "Internet/IT", "Other"]
STATUSES = ["Submitted", "In Progress", "Resolved", "Rejected"]

class PostgresConnection:
    """Small compatibility layer so existing parameterized queries work on PostgreSQL."""
    def __init__(self, url):
        self.connection = psycopg.connect(url, row_factory=dict_row)
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type:
                self.connection.rollback()
            else:
                self.connection.commit()
        finally:
            self.connection.close()
        return False
    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)

def db():
    if DATABASE_URL:
        return PostgresConnection(DATABASE_URL)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        if DATABASE_URL:
            con.execute("""CREATE TABLE IF NOT EXISTS users(
                id BIGSERIAL PRIMARY KEY, username TEXT UNIQUE, password TEXT, role TEXT)""")
            con.execute("""CREATE TABLE IF NOT EXISTS complaints(
                id BIGSERIAL PRIMARY KEY, user_id BIGINT, title TEXT, description TEXT,
                category TEXT, priority TEXT, location TEXT, latitude TEXT, longitude TEXT,
                photo TEXT, repair_photo TEXT, roll_no TEXT, status TEXT DEFAULT 'Submitted',
                staff_note TEXT DEFAULT '', created_at TEXT, updated_at TEXT, phone TEXT, assigned_staff_id BIGINT, branch TEXT, due_at TEXT)""")
            complaint_columns = [row["column_name"] for row in con.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='complaints'").fetchall()]
        else:
            con.execute("""CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, role TEXT)""")
            con.execute("""CREATE TABLE IF NOT EXISTS complaints(
                id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, title TEXT, description TEXT,
                category TEXT, priority TEXT, location TEXT, latitude TEXT, longitude TEXT,
                photo TEXT, repair_photo TEXT, roll_no TEXT, status TEXT DEFAULT 'Submitted',
                staff_note TEXT DEFAULT '', created_at TEXT, updated_at TEXT, phone TEXT, assigned_staff_id INTEGER, branch TEXT, due_at TEXT)""")
            complaint_columns = [row["name"] for row in con.execute("PRAGMA table_info(complaints)").fetchall()]
        if "phone" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN phone TEXT")
        if "branch" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN branch TEXT")
        if "roll_no" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN roll_no TEXT")
        if "gps_verified" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN gps_verified TEXT DEFAULT 'Not verified'")
        if "assigned_staff_id" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN assigned_staff_id BIGINT" if DATABASE_URL else "ALTER TABLE complaints ADD COLUMN assigned_staff_id INTEGER")
        con.execute("""CREATE TABLE IF NOT EXISTS student_records(id BIGSERIAL PRIMARY KEY, roll_no TEXT NOT NULL UNIQUE, branch_code TEXT NOT NULL, branch_name TEXT NOT NULL, created_at TEXT NOT NULL)""" if DATABASE_URL else """CREATE TABLE IF NOT EXISTS student_records(id INTEGER PRIMARY KEY AUTOINCREMENT, roll_no TEXT NOT NULL UNIQUE, branch_code TEXT NOT NULL, branch_name TEXT NOT NULL, created_at TEXT NOT NULL)""")
        if "branch_code" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN branch_code TEXT")
        if "due_at" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN due_at TEXT")
        con.execute("""CREATE TABLE IF NOT EXISTS staff_locations(staff_id BIGINT PRIMARY KEY, latitude TEXT, longitude TEXT, sharing INTEGER DEFAULT 0, updated_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS notifications(id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, target_url TEXT NOT NULL, created_at TEXT NOT NULL)""" if DATABASE_URL else """CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, target_url TEXT NOT NULL, created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS complaint_timeline(id BIGSERIAL PRIMARY KEY, complaint_id BIGINT NOT NULL, status TEXT NOT NULL, note TEXT DEFAULT '', created_at TEXT NOT NULL)""" if DATABASE_URL else """CREATE TABLE IF NOT EXISTS complaint_timeline(id INTEGER PRIMARY KEY AUTOINCREMENT, complaint_id INTEGER NOT NULL, status TEXT NOT NULL, note TEXT DEFAULT '', created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS student_feedback(id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL, complaint_id BIGINT, rating INTEGER NOT NULL, comments TEXT DEFAULT '', created_at TEXT NOT NULL)""" if DATABASE_URL else """CREATE TABLE IF NOT EXISTS student_feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, complaint_id INTEGER, rating INTEGER NOT NULL, comments TEXT DEFAULT '', created_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS college_notices(id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, created_by BIGINT, created_at TEXT NOT NULL, updated_at TEXT)""" if DATABASE_URL else """CREATE TABLE IF NOT EXISTS college_notices(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL, created_by INTEGER, created_at TEXT NOT NULL, updated_at TEXT)""")
        admin_username=os.environ.get("ADMIN_USERNAME","admin").strip()
        admin_password=os.environ.get("ADMIN_PASSWORD","ChangeMe123!")
        admin_user=con.execute("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
        if admin_user:
            con.execute("UPDATE users SET username=?,password=? WHERE id=?",
                        (admin_username,generate_password_hash(admin_password),admin_user["id"]))
        else:
            con.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                        (admin_username,generate_password_hash(admin_password),"admin"))

init_db()

def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return fn(*a, **kw)
    return wrapper

@app.route("/api/notifications")
@login_required
def api_notifications():
    try:
        after_id = max(0, int(request.args.get("after", "0")))
    except (TypeError, ValueError):
        after_id = 0
    with db() as con:
        latest = con.execute("SELECT COALESCE(MAX(id),0) AS n FROM notifications WHERE user_id=?", (session["user_id"],)).fetchone()["n"]
        if request.args.get("bootstrap") == "1":
            return jsonify({"latest_id": latest, "notifications": []})
        rows = con.execute("SELECT id,title,body,target_url,created_at FROM notifications WHERE user_id=? AND id>? ORDER BY id ASC LIMIT 25", (session["user_id"], after_id)).fetchall()
    return jsonify({"latest_id": latest, "notifications": [dict(row) for row in rows]})

def staff_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if session.get("role") not in ("admin", "staff"):
            flash("Staff/Admin access required.")
            return redirect(url_for("dashboard"))
        return fn(*a, **kw)
    return wrapper

def classify(text):
    t = text.lower()
    rules = {
        "Electrical": ["light", "fan", "electric", "wire", "switch", "power"],
        "Water": ["water", "tap", "leak", "pipe", "washroom"],
        "Cleanliness": ["dirty", "clean", "garbage", "dust", "toilet", "waste"],
        "Classroom": ["class", "board", "projector", "bench"],
        "Furniture": ["chair", "table", "desk", "broken"],
        "Internet/IT": ["wifi", "internet", "computer", "network", "printer"]
    }
    for category, words in rules.items():
        if any(w in t for w in words):
            return category
    return "Other"

def save_image(file):
    if not file or not file.filename:
        return None
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in ALLOWED:
        return None
    name = secrets.token_hex(12) + "." + ext
    file.save(os.path.join(UPLOAD_DIR, name))
    return name

def send_notification(subject, body):
    host = os.environ.get("SMTP_HOST")
    if not host:
        return
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", ""))
    msg["To"] = os.environ.get("NOTIFY_EMAIL", "")
    if not msg["To"]:
        return
    msg.set_content(body)
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587"))) as server:
        server.starttls()
        server.login(os.environ.get("SMTP_USER", ""), os.environ.get("SMTP_PASSWORD", ""))
        server.send_message(msg)

def send_sms(phone, message):
    """Send an SMS through a configured Twilio account. Returns False if not configured or failed."""
    sid=os.environ.get("TWILIO_ACCOUNT_SID","").strip()
    token=os.environ.get("TWILIO_AUTH_TOKEN","").strip()
    sender=os.environ.get("TWILIO_PHONE_NUMBER","").strip()
    if not (sid and token and sender and phone):
        return False
    recipient=phone if phone.startswith("+") else "+91"+phone
    endpoint="https://api.twilio.com/2010-04-01/Accounts/"+sid+"/Messages.json"
    payload=urlparse.urlencode({"To":recipient,"From":sender,"Body":message}).encode()
    auth=base64.b64encode((sid+":"+token).encode()).decode()
    req=urlrequest.Request(endpoint,data=payload,headers={"Authorization":"Basic "+auth,"Content-Type":"application/x-www-form-urlencoded"})
    try:
        with urlrequest.urlopen(req,timeout=12) as response:
            return 200 <= response.status < 300
    except Exception:
        app.logger.exception("SMS provider request failed")
        return False


STYLE = """
<style>
*{box-sizing:border-box}body{margin:0;font-family:Arial,sans-serif;background:#f3f6fb;color:#172033}
nav{background:#14213d;color:white;padding:16px 5%;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
nav a{color:white;text-decoration:none;margin-right:14px}.wrap{max-width:1100px;margin:28px auto;padding:0 16px}
.card{background:white;padding:22px;border-radius:14px;box-shadow:0 4px 18px #18284812;margin-bottom:18px}
h1,h2{margin-top:0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
input,textarea,select{width:100%;padding:11px;margin:7px 0 14px;border:1px solid #ccd4e0;border-radius:8px}
button,.btn{background:#1769aa;color:white;border:0;padding:11px 16px;border-radius:8px;cursor:pointer;text-decoration:none;display:inline-block}
small,.muted{color:#64748b}.pill{padding:5px 9px;background:#e7f0ff;border-radius:20px;font-size:12px}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:10px;border-bottom:1px solid #e5eaf1}
.alert{padding:10px;background:#fff1d6;border-radius:8px;margin-bottom:12px}
img.preview{max-width:180px;border-radius:8px} .actions{display:flex;gap:10px;flex-wrap:wrap}

/* CampusFix AI modern G.P. Purnea dashboard */
body:has(.cf-dashboard)>nav{display:none}
body:has(.cf-dashboard){background:#edf3ff;color:#10224d}
.cf-dashboard{display:grid;grid-template-columns:220px minmax(0,1fr);gap:22px;max-width:1440px;margin:0 auto;padding:22px}
.cf-side{background:#071b50;color:#fff;border-radius:22px;padding:24px 16px;min-height:calc(100vh - 44px);display:flex;flex-direction:column;gap:12px}
.cf-brand{font-size:23px;font-weight:800;margin-bottom:2px}.cf-tag{font-size:12px;color:#c7d7ff;line-height:1.5;margin-bottom:22px}
.cf-side a{color:#eaf1ff;text-decoration:none;padding:12px;border-radius:11px;display:block;font-weight:600}
.cf-side a:hover,.cf-side a.active{background:#1769e8}
.cf-side .cf-motto{margin-top:auto;color:#fbd34d;font-weight:700;font-style:italic;line-height:1.5}
.cf-main{min-width:0}.cf-top{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;margin:5px 4px 18px}
.cf-college{font-size:clamp(22px,3vw,32px);font-weight:800;color:#10285b}.cf-college small{display:block;font-size:13px;color:#52678d;margin-top:3px}
.cf-live{background:#dcfce7;color:#15803d;border-radius:30px;padding:9px 16px;font-weight:700}
.cf-hero{border-radius:22px;padding:34px 30px;margin-bottom:18px;background:linear-gradient(115deg,#dcecff 0%,#eff6ff 48%,#c5ddff 100%);border:1px solid #d5e4ff;position:relative;overflow:hidden}
.cf-hero:after{content:'G.P. PURNEA';position:absolute;right:28px;bottom:22px;font-size:clamp(20px,4vw,48px);font-weight:900;color:#1769aa;opacity:.12;letter-spacing:2px}
.cf-hero h1{font-size:clamp(27px,4vw,44px);color:#09265c;margin:0 0 8px}.cf-hero p{color:#35517f;margin:0;max-width:680px}
.cf-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:18px}
.cf-stat{background:#fff;border:1px solid #e1eaff;border-radius:17px;padding:18px;box-shadow:0 5px 18px #12346a0c}
.cf-stat b{display:block;font-size:30px;color:#10285b}.cf-stat span{font-size:13px;color:#526078;font-weight:600}
.cf-lower{display:grid;grid-template-columns:1fr 1.35fr;gap:16px}
.cf-panel{background:#fff;border:1px solid #e1eaff;border-radius:18px;padding:20px;box-shadow:0 5px 18px #12346a0c;min-width:0}
.cf-panel h2{font-size:19px;color:#10285b;margin-bottom:16px}
.cf-actions{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.cf-action{display:block;padding:16px 13px;border-radius:13px;background:#1769e8;color:#fff;text-decoration:none;font-weight:700;line-height:1.35}
.cf-action.green{background:#16a34a}.cf-action.purple{background:#7045e8}.cf-action.orange{background:#ea8508}
.cf-tablewrap{overflow-x:auto}.cf-dashboard table{min-width:620px}.cf-dashboard th{color:#60708e;font-size:12px;text-transform:uppercase}
.cf-dashboard .pill{background:#e8f1ff;color:#1756ad;font-weight:700}
.cf-foot{text-align:center;color:#667a9d;font-size:12px;padding:20px 0 4px}
@media(max-width:900px){.cf-dashboard{grid-template-columns:1fr;padding:12px}.cf-side{min-height:auto;display:flex;flex-direction:row;align-items:center;flex-wrap:wrap;padding:13px}.cf-tag,.cf-motto{display:none}.cf-side a{padding:9px}.cf-stats{grid-template-columns:repeat(2,minmax(0,1fr))}.cf-lower{grid-template-columns:1fr}}
@media(max-width:520px){.cf-stats{gap:8px}.cf-stat{padding:13px}.cf-stat b{font-size:24px}.cf-hero{padding:24px 18px}.cf-actions{grid-template-columns:1fr 1fr}}

</style>
"""
NAV = """<nav><div><b>CampusFix AI</b> <small style="color:#dbeafe">Report it • Prioritize it • Fix it</small></div>
<div>{% if session.get('user_id') %}<a href="{{url_for('dashboard')}}">Dashboard</a><a href="{{url_for('set_language',lang='hi' if session.get('lang')!='hi' else 'en')}}">{{'English' if session.get('lang')=='hi' else 'हिंदी'}}</a>{% if session.get('role') == 'admin' %}<a href="{{url_for('admin_dashboard')}}">Admin Dashboard</a><a href="{{url_for('admin_staff_tracking')}}">Staff Location</a><a href="{{url_for('advanced_admin_dashboard')}}">Advanced Dashboard</a><a href="{{url_for('manage_notices')}}">Manage Notices</a>{% elif session.get('role') == 'staff' %}<a href="{{url_for('staff_work_panel')}}">Staff Work Panel</a><a href="{{url_for('staff_location')}}">Share My Location</a>{% endif %}<a href="{{url_for('new_complaint')}}">New Complaint</a><a href="{{url_for('notice_board')}}">Notice Board</a><a href="{{url_for('advanced_search')}}">Search Complaints</a><a href="{{url_for('qr_complaint')}}">QR Complaint</a><a href="{{url_for('feedback')}}">Feedback</a>{% if session.get('role') in ['admin','staff'] %}<a href="{{url_for('export_csv')}}">Export CSV</a><a href="{{url_for('export_excel')}}">Excel Report</a><a href="{{url_for('download_backup')}}">Database Backup (JSON)</a>{% endif %}<a href="{{url_for('logout')}}">Logout</a>{% else %}<a href="{{url_for('login')}}">Login</a><a href="{{url_for('register')}}">Register</a>{% endif %}</div></nav>"""
def page(title, body):
    return render_template_string("<!doctype html><title>"+title+"</title>"+STYLE+NAV+
        "<div class='wrap'>{% with msgs=get_flashed_messages() %}{% for m in msgs %}<div class='alert'>{{m}}</div>{% endfor %}{% endwith %}"+body+"</div>", categories=CATEGORIES, statuses=STATUSES)

@app.route("/")
def home():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))
    return render_template("index.html")

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        username=request.form.get("username","").strip()
        password=request.form.get("password","")
        if len(username)<3 or len(password)<8:
            flash("Student ID/Username कम से कम 3 अक्षर और Password कम से कम 8 अक्षर का होना चाहिए.")
        else:
            try:
                with db() as con:
                    cur=con.execute("INSERT INTO users(username,password,role) VALUES(?,?,?) RETURNING id",
                                (username,generate_password_hash(password),"student"))
                    new_user=cur.fetchone()
                # Registration is committed before the student is signed in.
                session.clear()
                session.update(user_id=new_user["id"],username=username,role="student")
                flash("Student account successfully created. आपका ID इसी username के रूप में सेव है.")
                return redirect(url_for("dashboard"))
            except (sqlite3.IntegrityError, psycopg.errors.UniqueViolation):
                flash("यह Student ID/Username पहले से मौजूद है. Login करें या दूसरा ID चुनें.")
            except Exception:
                app.logger.exception("Student registration failed")
                flash("Account save नहीं हो पाया. कृपया कुछ देर बाद फिर कोशिश करें.")
    return page("Register", """<div class="card"><h2>Create Student Account</h2><p class="muted">Student ID/Username और Password बनाएं. Account बनने के बाद आप सीधे Student Dashboard पर पहुंचेंगे.</p><form method="post"><label>Student ID / Username</label><input name="username" required minlength="3" maxlength="50" autocomplete="username"><label>Password (कम से कम 8 अक्षर)</label><input name="password" type="password" required minlength="8" autocomplete="new-password"><button>Create Student Account</button></form><p class="muted">पहले से account है? <a href="{{url_for('login')}}">Student Login</a></p></div>""")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        username=request.form.get("username","").strip()
        password=request.form.get("password","")
        with db() as con:
            user=con.execute("SELECT * FROM users WHERE username=?",(username,)).fetchone()
            valid = bool(user and check_password_hash(user["password"], password))
            # Keep the admin login aligned with the current Render environment password.
            env_admin_password=os.environ.get("ADMIN_PASSWORD","")
            if user and user["username"]==os.environ.get("ADMIN_USERNAME","admin").strip() and env_admin_password and secrets.compare_digest(password, env_admin_password):
                valid=True
                con.execute("UPDATE users SET password=? WHERE id=?",
                            (generate_password_hash(env_admin_password), user["id"]))
        if user and valid:
            session.clear()
            session.update(user_id=user["id"],username=user["username"],role=user["role"])
            return redirect(url_for("dashboard"))
        flash("Invalid username or password. Check username spelling and password, then try again.")
    return page("Login", """<div class="card"><h2>Login</h2><form method="post"><label>Username</label><input name="username" required><label>Password</label><input name="password" type="password" required><button>Login</button></form><p class="muted">First-time admin: username configured by college; set ADMIN_USERNAME and ADMIN_PASSWORD in Render.</p></div>""")

@app.route("/admin-login", methods=["GET","POST"])
def admin_login():
    if request.method=="POST":
        username=request.form.get("username","").strip()
        password=request.form.get("password","")
        with db() as con:
            user=con.execute("SELECT * FROM users WHERE username=?",(username,)).fetchone()
            env_admin_password=os.environ.get("ADMIN_PASSWORD","")
            valid=bool(user and user["role"]=="admin" and check_password_hash(user["password"],password))
            if user and user["role"]=="admin" and user["username"]==os.environ.get("ADMIN_USERNAME","admin").strip() and env_admin_password and secrets.compare_digest(password,env_admin_password):
                valid=True
                con.execute("UPDATE users SET password=? WHERE id=?",(generate_password_hash(env_admin_password),user["id"]))
        if user and user["role"]=="admin" and valid:
            session.clear()
            session.update(user_id=user["id"],username=user["username"],role="admin")
            return redirect(url_for("admin_dashboard"))
        flash("Admin username ya password galat hai.")
    return page("Admin Login", '<div class="card"><h2>College Admin Login</h2><p class="muted">Yeh login sirf authorized college administrator ke liye hai.</p><form method="post"><label>Admin Username</label><input name="username" required autocomplete="username"><label>Admin Password</label><input name="password" type="password" required autocomplete="current-password"><button>Open Admin Dashboard</button></form></div>')

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("home"))

@app.route("/admin/dashboard")
@login_required
def admin_dashboard():
    # Private college management dashboard: only the admin role may enter.
    if session.get("role") != "admin":
        return "College management access required.", 403
    selected_status=request.args.get("status","All")
    if selected_status not in ["All"]+STATUSES:
        selected_status="All"
    with db() as con:
        total=con.execute("SELECT COUNT(*) n FROM complaints").fetchone()["n"]
        counts={st:con.execute("SELECT COUNT(*) n FROM complaints WHERE status=?",(st,)).fetchone()["n"] for st in STATUSES}
        student_count=con.execute("SELECT COUNT(*) n FROM users WHERE role='student'").fetchone()["n"]
        staff_count=con.execute("SELECT COUNT(*) n FROM users WHERE role='staff'").fetchone()["n"]
        staff_rows=con.execute("SELECT id,username FROM users WHERE role='staff' ORDER BY username").fetchall()
        if selected_status=="All":
            rows=con.execute("""SELECT c.*,u.username FROM complaints c JOIN users u ON u.id=c.user_id ORDER BY c.id DESC LIMIT 250""").fetchall()
        else:
            rows=con.execute("""SELECT c.*,u.username FROM complaints c JOIN users u ON u.id=c.user_id WHERE c.status=? ORDER BY c.id DESC LIMIT 250""",(selected_status,)).fetchall()
    body="""<style>
    .mgmt{max-width:1380px;margin:24px auto;padding:0 18px;color:#13264d}
    .mgmt-head{background:linear-gradient(120deg,#071b50,#174b9b);color:white;border-radius:20px;padding:26px;display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}
    .mgmt-head h1{margin:0 0 7px;font-size:clamp(24px,4vw,36px)}.mgmt-head p{margin:0;color:#d5e5ff}
    .mgmt-nav{display:flex;gap:9px;flex-wrap:wrap}.mgmt-nav a{background:#ffffff1c;border:1px solid #ffffff55;padding:10px 13px;border-radius:10px;color:white;text-decoration:none;font-weight:700}
    .mgmt-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:13px;margin:18px 0}
    .mgmt-stat{background:white;border:1px solid #e1e9f7;border-radius:15px;padding:17px;box-shadow:0 5px 18px #102b5c0a}
    .mgmt-stat b{display:block;font-size:29px;color:#123d83}.mgmt-stat span{font-size:13px;color:#62718a;font-weight:650}
    .mgmt-panel{background:white;border:1px solid #e1e9f7;border-radius:16px;padding:19px;box-shadow:0 5px 18px #102b5c0a}
    .mgmt-filter{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:8px 0 16px}.mgmt-filter select{max-width:220px;margin:0}.mgmt-table{overflow-x:auto}.mgmt-table table{min-width:850px}.mgmt-table th{font-size:12px;text-transform:uppercase;color:#62718a}
    .mgmt-table a{color:#1769c2;font-weight:700}.mgmt-pill{display:inline-block;padding:5px 9px;border-radius:20px;background:#eaf2ff;color:#174b96;font-size:12px;font-weight:750}
    @media(max-width:650px){.mgmt-stats{grid-template-columns:repeat(2,minmax(0,1fr))}.mgmt-head{padding:20px}}
    </style>
    <main class="mgmt">
    <header class="mgmt-head"><div><div style="font-size:12px;letter-spacing:1.5px;font-weight:800;color:#a9ccff">G.P. PURNEA · PRIVATE MANAGEMENT</div><h1>College Admin Dashboard</h1><p>Manage campus complaints, staff accounts and resolution progress.</p></div>
    <nav class="mgmt-nav"><a href="{{url_for('create_staff')}}">＋ Create Staff</a><a href="/admin/student-verification">Student Verification</a><a href="{{url_for('export_csv')}}">↓ Export CSV</a><a href="{{url_for('export_excel')}}">↓ Excel Report</a><a href="{{url_for('export_excel')}}">↓ Excel Report</a><a href="{{url_for('advanced_admin_dashboard')}}">Advanced Dashboard</a><a href="{{url_for('logout')}}">Logout</a></nav></header>
    <section class="mgmt-stats">
      <div class="mgmt-stat"><b>{{total}}</b><span>Total Complaints</span></div>
      <div class="mgmt-stat"><b>{{counts.get('Submitted',0)}}</b><span>New / Submitted</span></div>
      <div class="mgmt-stat"><b>{{counts.get('In Progress',0)}}</b><span>In Progress</span></div>
      <div class="mgmt-stat"><b>{{counts.get('Resolved',0)}}</b><span>Resolved</span></div>
      <div class="mgmt-stat"><b>{{counts.get('Rejected',0)}}</b><span>Rejected</span></div>
      <div class="mgmt-stat"><b>{{student_count}} / {{staff_count}}</b><span>Students / Staff Accounts</span></div>
    </section>
    <section class="mgmt-panel"><h2>All Campus Complaints</h2>
    <form class="mgmt-filter" method="get"><label for="status">Filter by status</label><select id="status" name="status">{% for st in ['All']+statuses %}<option value="{{st}}" {% if st==selected_status %}selected{% endif %}>{{st}}</option>{% endfor %}</select><button type="submit">Apply Filter</button><a href="{{url_for('admin_dashboard')}}">Clear</a></form>
    <div class="mgmt-table">{% if rows %}<table><thead><tr><th>ID</th><th>Student</th><th>Roll No.</th><th>Branch</th><th>Complaint</th><th>Category</th><th>Priority</th><th>Location</th><th>Status</th><th>Assigned Staff</th><th>Updated</th><th>Action</th></tr></thead><tbody>{% for c in rows %}<tr><td>#{{c.id}}</td><td>{{c.username}}</td><td>{{c.roll_no or '—'}}</td><td>{{c.branch or '—'}}</td><td>{{c.title}}</td><td>{{c.category}}</td><td>{{c.priority}}</td><td>{{c.location or '—'}}</td><td><span class="mgmt-pill">{{c.status}}</span></td><td><form method="post" action="{{url_for('assign_complaint',cid=c.id)}}"><select name="staff_id" aria-label="Assign staff"><option value="">Unassigned</option>{% for st in staff_rows %}<option value="{{st.id}}" {% if c.assigned_staff_id==st.id %}selected{% endif %}>{{st.username}}</option>{% endfor %}</select><button type="submit">Assign</button></form></td><td>{{c.updated_at or c.created_at}}</td><td><a href="{{url_for('detail',cid=c.id)}}">Review / Update</a> · <a href="{{url_for('complaint_timeline',cid=c.id)}}">Timeline</a></td></tr>{% endfor %}</tbody></table>{% else %}<p>No complaints in this view.</p>{% endif %}</div>
    <p class="muted" style="margin-top:14px">For privacy, this management area is visible only to the college admin account. Staff can update assigned complaint progress after signing in.</p>
    </section></main>"""
    return render_template_string(STYLE+NAV+body,rows=rows,total=total,counts=counts,student_count=student_count,staff_count=staff_count,staff_rows=staff_rows,selected_status=selected_status,statuses=STATUSES)

@app.route("/dashboard")
@login_required
def dashboard():
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))
    with db() as con:
        if session["role"] == "staff":
            rows=con.execute("""SELECT c.*,u.username FROM complaints c JOIN users u ON u.id=c.user_id WHERE c.assigned_staff_id=? ORDER BY c.id DESC""",(session["user_id"],)).fetchall()
            counts={st:con.execute("SELECT COUNT(*) n FROM complaints WHERE assigned_staff_id=? AND status=?",(session["user_id"],st)).fetchone()["n"] for st in STATUSES}
        elif session["role"] == "admin":
            rows=[]
            counts={st:0 for st in STATUSES}
        else:
            rows=con.execute("SELECT * FROM complaints WHERE user_id=? ORDER BY id DESC",(session["user_id"],)).fetchall()
            counts={st:con.execute("SELECT COUNT(*) n FROM complaints WHERE user_id=? AND status=?",(session["user_id"],st)).fetchone()["n"] for st in STATUSES}
    body="""<div class="cf-dashboard">
    <aside class="cf-side"><div class="cf-brand">CampusFix <span style="color:#60a5fa">AI</span></div><div class="cf-tag">G.P. Purnea Campus Support<br>Report it • Prioritize it • Fix it</div>
    <a class="active" href="{{url_for('dashboard')}}">⌂ &nbsp; Dashboard</a><a href="{{url_for('dashboard')}}">▤ &nbsp; My Complaints</a>
    <a href="{{url_for('new_complaint')}}">＋ &nbsp; New Complaint</a><a href="{{url_for('logout')}}">⇥ &nbsp; Logout</a>
    <div class="cf-motto">Together for a<br>Better Campus</div></aside>
    <main class="cf-main"><div class="cf-top"><div class="cf-college">G.P. Purnea <small>Government Polytechnic / College Campus · CampusFix AI</small></div><div class="cf-live">● Campus Support Portal</div></div>
    <section class="cf-hero"><h1>Welcome to CampusFix AI</h1><p>G.P. Purnea Campus Support System — report campus issues, follow their progress and help build a better campus.</p><p style="font-weight:700;margin-top:12px">Report it, Prioritize it and Fix it.</p></section>
    <section class="cf-stats"><div class="cf-stat"><b>{{rows|length}}</b><span>Complaints Shown</span></div><div class="cf-stat"><b>{{counts.get('Resolved',0)}}</b><span>Resolved</span></div><div class="cf-stat"><b>{{counts.get('Submitted',0)}}</b><span>Submitted</span></div><div class="cf-stat"><b>{{counts.get('In Progress',0)}}</b><span>In Progress</span></div></section>
    <section class="cf-lower"><div class="cf-panel"><h2>⚡ Quick Actions</h2><div class="cf-actions"><a class="cf-action" href="{{url_for('new_complaint')}}">📢<br>Report a Complaint →</a><a class="cf-action green" href="#my-complaints">📍<br>Track Complaint →</a><a class="cf-action purple" href="#about-campus">ⓘ<br>About G.P. Purnea →</a><a class="cf-action orange" href="{{url_for('new_complaint')}}">＋<br>New Report →</a></div></div>
    <div class="cf-panel" id="my-complaints"><h2>◷ {% if session.role in ['admin','staff'] %}Recent Complaints{% else %}My Recent Complaints{% endif %}</h2><div class="cf-tablewrap">{% if rows %}<table><tr><th>ID</th><th>Title</th><th>Category</th><th>Priority</th><th>Status</th><th>Created</th><th></th></tr>{% for c in rows %}<tr><td>#{{c.id}}</td><td>{{c.title}}</td><td>{{c.category}}</td><td>{{c.priority}}</td><td><span class="pill">{{c.status}}</span></td><td>{{c.created_at}}</td><td><a href="{{url_for('detail',cid=c.id)}}">View</a></td></tr>{% endfor %}</table>{% else %}<p>No complaints yet. Submit your first campus complaint.</p>{% endif %}</div></div></section>
    <div class="cf-panel" id="about-campus" style="margin-top:16px"><h2>✦ CampusFix Features</h2><div class="grid"><div>✓ Easy Complaint Reporting</div><div>✓ Complaint Status Tracking</div><div>✓ Admin & Staff Dashboard</div><div>✓ Complaint Notifications</div></div></div><div class="cf-foot">G.P. Purnea &nbsp; | &nbsp; CampusFix AI — A Step Towards a Smart Campus</div></main></div>"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>", rows=rows, counts=counts)

@app.route("/complaint/new", methods=["GET","POST"])
@login_required
def new_complaint():
    if request.method=="POST":
        title=request.form.get("title","").strip(); desc=request.form.get("description","").strip()
        roll_no=request.form.get("roll_no","").strip()
        branch=request.form.get("branch","").strip()
        phone=re.sub(r"\D","",request.form.get("phone",""))
        sms_consent=request.form.get("sms_consent")=="yes"
        latitude=request.form.get("latitude","").strip()
        longitude=request.form.get("longitude","").strip()
        gps_verified="Not verified"
        try:
            if latitude and longitude:
                distance=campus_distance_m(latitude,longitude)
                gps_verified="Verified" if distance <= CAMPUS_RADIUS_METERS else "Outside campus"
        except (TypeError, ValueError):
            latitude=longitude=""
        if not title or not desc:
            flash("Please enter title and description.")
        elif not re.fullmatch(r"[A-Za-z0-9/-]{2,20}",roll_no):
            flash("Please enter a valid roll number (2–20 letters/numbers).")
        elif not re.fullmatch(r"[A-Za-z0-9-]{2,12}",request.form.get("branch_code","").strip()):
            flash("Please enter your branch (maximum 80 characters).")
        elif not re.fullmatch(r"[6-9][0-9]{9}",phone):
            flash("Please enter a valid 10-digit Indian mobile number.")
        elif not sms_consent:
            flash("Please confirm consent to receive complaint status SMS updates.")
        elif gps_verified != "Verified":
            flash("Complaint submit nahi hui: pehle GPS verify karein aur G.P. Purnea campus ke 250 metre ke andar hon. Location permission allow karke dobara Verify Campus GPS dabayein.")
        else:
            category=request.form.get("category") or classify(title+" "+desc)
            priority=request.form.get("priority","Medium")
            if priority not in ("Low","Medium","High"): priority="Medium"
            photo=save_image(request.files.get("photo"))
            now=datetime.now().strftime("%Y-%m-%d %H:%M")
            branch_code=request.form.get("branch_code","").strip().upper()
            roll_no=roll_no.upper()
            with db() as con:
                verified_student=con.execute("SELECT branch_code,branch_name FROM student_records WHERE roll_no=?",(roll_no,)).fetchone()
                if not verified_student or verified_student["branch_code"] != branch_code:
                    flash("Verification failed: Roll Number aur Branch Code match nahi karte. Admin se record add karwayein.")
                    return redirect(url_for("new_complaint"))
                branch=verified_student["branch_name"]
                dupes=con.execute("""SELECT id,title,status FROM complaints WHERE roll_no=? AND category=? AND status NOT IN ('Resolved','Rejected') ORDER BY id DESC LIMIT 5""",(roll_no,category)).fetchall()
                cur=con.execute("""INSERT INTO complaints(user_id,title,description,category,priority,location,latitude,longitude,photo,created_at,updated_at,phone,roll_no,gps_verified,branch,branch_code) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",(session["user_id"],title,desc,category,priority,request.form.get("location",""),latitude,longitude,photo,now,now,phone,roll_no,gps_verified,branch,branch_code))
                cid=cur.fetchone()["id"]
                con.execute("INSERT INTO complaint_timeline(complaint_id,status,note,created_at) VALUES(?,?,?,?)",(cid,"Submitted","शिकायत दर्ज की गई",now))
                admins=con.execute("SELECT id FROM users WHERE role='admin'").fetchall()
                for admin in admins:
                    con.execute("INSERT INTO notifications(user_id,title,body,target_url,created_at) VALUES(?,?,?,?,?)", (admin["id"],"नई शिकायत #"+str(cid),title,"/admin/dashboard",datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            try: send_notification("New CampusFix complaint #"+str(cid),title+"\n"+desc)
            except Exception: pass
            sms_sent=send_sms(phone,"CampusFix: Your complaint #"+str(cid)+" has been submitted. We will SMS you when its status changes.")
            if dupes:
                flash("ध्यान दें: इसी Roll Number और Category में पहले से शिकायतें हैं: "+", ".join("#"+str(x["id"]) for x in dupes)+". नई शिकायत फिर भी दर्ज कर दी गई है।")
            if sms_sent:
                flash("Complaint submitted. SMS confirmation sent; future status updates will also be sent.")
            else:
                flash("Complaint submitted, but SMS is not active yet. The SMS service must be configured by the admin.")
            return redirect(url_for("dashboard"))
    return page("New Complaint", """<div class="card"><h2>Submit a Complaint</h2><form method="post" enctype="multipart/form-data">
    <label>Problem title</label><input name="title" required>
    <label>Description</label><textarea name="description" rows="4" required></textarea>
    <label>Category (choose Auto Detect if unsure)</label><select name="category"><option value="">Auto Detect</option>{% for c in categories %}<option>{{c}}</option>{% endfor %}</select>
    <label>Priority</label><select name="priority"><option>Low</option><option selected>Medium</option><option>High</option></select>
    <label>Campus location / building</label><input name="location" placeholder="e.g. Block A, Room 12">
    <input type="hidden" name="latitude" id="lat"><input type="hidden" name="longitude" id="lon">
    <button type="button" onclick="getLocation()">Capture GPS location</button> <small id="gpsmsg">GPS is optional; browser permission required.</small>
    <label>Problem photo (JPG/PNG/WEBP, max 8 MB)</label><input type="file" name="photo" accept="image/*" capture="environment">
    <button>Submit Complaint</button></form></div>
    <script>function getLocation(){const m=document.getElementById('gpsmsg');if(!navigator.geolocation){m.textContent='GPS not supported';return;}navigator.geolocation.getCurrentPosition(p=>{document.getElementById('lat').value=p.coords.latitude;document.getElementById('lon').value=p.coords.longitude;m.textContent='Location captured';},()=>m.textContent='Location permission denied or unavailable.');}</script>""").replace if False else page("New Complaint", """<div class="card"><h2>Submit a Complaint</h2><form method="post" enctype="multipart/form-data"><label>Roll Number</label><input name="roll_no" required minlength="2" maxlength="20" pattern="[A-Za-z0-9/-]{2,20}" placeholder="Enter your college roll number"><label>Branch Code</label><input name="branch_code" required maxlength="12" pattern="[A-Za-z0-9-]{2,12}" placeholder="e.g. ECE"><small>Roll Number aur Branch Code admin ke verified record se match hone chahiye.</small><label>Problem title</label><input name="title" required><label>Description</label><textarea name="description" rows="4" required></textarea><label>Mobile number (10 digits)</label><input name="phone" type="tel" inputmode="numeric" pattern="[6-9][0-9]{9}" maxlength="10" minlength="10" placeholder="Enter your 10-digit mobile number" required><label><input type="checkbox" name="sms_consent" value="yes" required style="width:auto;margin-right:8px">I agree to receive SMS about this complaint and its status updates.</label><small>Your number will be used only for complaint-related updates.</small><label>Category</label><select name="category"><option value="">Auto Detect</option>{% for c in categories %}<option>{{c}}</option>{% endfor %}</select><label>Priority</label><select name="priority"><option>Low</option><option selected>Medium</option><option>High</option></select><label>Campus location / building</label><input name="location"><input type="hidden" name="latitude" id="lat"><input type="hidden" name="longitude" id="lon"><button type="button" onclick="getLocation()">Verify Campus GPS</button> <small id="gpsmsg">Allow location. Mandatory: complaint tabhi submit hogi jab GPS G.P. Purnea campus ke 250 metres ke andar verify hoga.</small><label>Problem photo (max 8 MB)</label><input type="file" name="photo" accept="image/*" capture="environment"><button>Submit Complaint</button></form></div><script>function getLocation(){let m=document.getElementById('gpsmsg');if(!navigator.geolocation){m.textContent='GPS unavailable';return;}navigator.geolocation.getCurrentPosition(p=>{document.getElementById('lat').value=p.coords.latitude;document.getElementById('lon').value=p.coords.longitude;m.textContent='GPS captured. Campus ke 250 metres ke andar hone par hi complaint submit hogi.';},()=>m.textContent='GPS permission denied. Permission allow karke dobara try karein; bina GPS complaint submit nahi hogi.',{enableHighAccuracy:true,timeout:15000,maximumAge:0});}</script>""")

@app.route("/complaint/<int:cid>", methods=["GET","POST"])
@login_required
def detail(cid):
    with db() as con:
        c=con.execute("SELECT c.*,u.username FROM complaints c JOIN users u ON u.id=c.user_id WHERE c.id=?",(cid,)).fetchone()
        if not c: return "Complaint not found",404
        if session["role"] == "student" and c["user_id"] != session["user_id"]: return "Forbidden",403
        if session["role"] == "staff" and c["assigned_staff_id"] != session["user_id"]: return "Forbidden",403
        if request.method=="POST" and session["role"] in ("admin","staff"):
            status=request.form.get("status","Submitted")
            if status not in STATUSES: status="Submitted"
            repair=save_image(request.files.get("repair_photo"))
            note=request.form.get("staff_note","")
            due_at=request.form.get("due_at","").strip() if session.get("role")=="admin" else c["due_at"]
            if due_at and not re.fullmatch(r"\d{4}-\d{2}-\d{2}",due_at): due_at=c["due_at"]
            con.execute("UPDATE complaints SET status=?,staff_note=?,repair_photo=COALESCE(?,repair_photo),due_at=?,updated_at=? WHERE id=?",
                        (status,note,repair,due_at,datetime.now().strftime("%Y-%m-%d %H:%M"),cid))
            if status != c["status"] or note != (c["staff_note"] or ""):
                con.execute("INSERT INTO complaint_timeline(complaint_id,status,note,created_at) VALUES(?,?,?,?)",(cid,status,note,datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            if status != c["status"]:
                con.execute("INSERT INTO notifications(user_id,title,body,target_url,created_at) VALUES(?,?,?,?,?)",
                    (c["user_id"],"शिकायत का स्टेटस बदला", "Complaint #"+str(cid)+" का नया स्टेटस: "+status, "/complaint/"+str(cid), datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            if status != c["status"] and c["phone"]:
                send_sms(c["phone"],"CampusFix update: Complaint #"+str(cid)+" status is now "+status+". Log in to view details.")
            flash("Complaint updated.")
            return redirect(url_for("detail",cid=cid))
    body="""<div class="card"><h2>Complaint #{{c.id}} — {{c.title}}</h2><p><b>Status:</b> <span class="pill">{{c.status}}</span> &nbsp; <b>Priority:</b> {{c.priority}}</p><p><b>Category:</b> {{c.category}}</p><p><b>Location:</b> {{c.location or 'Not provided'}}</p><p><b>Description:</b><br>{{c.description}}</p><p><b>Submitted by:</b> {{c.username}} | <b>Roll No.:</b> {{c.roll_no or 'Not provided'}} | <b>Branch:</b> {{c.branch or 'Not provided'}} | {{c.created_at}}</p><p><b>Campus GPS:</b> {{c.gps_verified or "Not verified"}}{% if c.latitude and c.longitude %} ({{c.latitude}}, {{c.longitude}}){% endif %}</p>
    {% if c.photo %}<p>Problem photo:<br><img class="preview" src="{{url_for('uploads',name=c.photo)}}"></p>{% endif %}
    {% if c.repair_photo %}<p>Repair photo:<br><img class="preview" src="{{url_for('uploads',name=c.repair_photo)}}"></p>{% endif %}
    {% if c.staff_note %}<p><b>Staff note:</b> {{c.staff_note}}</p>{% endif %}<p><b>Work deadline:</b> {{c.due_at or "Not set"}}</p><p class="muted">Last updated: {{c.updated_at}}</p></div>
    {% if session.role in ['admin','staff'] %}<div class="card"><h2>Staff / Admin Update</h2><form method="post" enctype="multipart/form-data"><label>Status</label><select name="status">{% for s in statuses %}<option {% if s==c.status %}selected{% endif %}>{{s}}</option>{% endfor %}</select><label>Staff note</label><textarea name="staff_note">{{c.staff_note}}</textarea><label>After-repair photo</label><input type="file" name="repair_photo" accept="image/*">{% if session.role=='admin' %}<label>Work deadline (Admin only)</label><input type="date" name="due_at" value="{{c.due_at or ''}}">{% endif %}<button>Save Update</button></form></div>{% endif %}"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>",c=c,statuses=STATUSES)

@app.route("/uploads/<name>")
@login_required
def uploads(name):
    return send_from_directory(UPLOAD_DIR, name)

@app.route("/export.csv")
@login_required
@staff_required
def export_csv():
    with db() as con: rows=con.execute("SELECT id,title,description,category,priority,location,roll_no,branch,status,created_at,updated_at FROM complaints ORDER BY id DESC").fetchall()
    out=io.StringIO(); w=csv.writer(out); w.writerow(rows[0].keys() if rows else ["id","title","description","category","priority","location","roll_no","branch","status","created_at","updated_at"])
    for r in rows: w.writerow(list(r))
    return Response(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=campusfix_reports.csv"})

@app.route("/admin/student-verification", methods=["GET","POST"])
@login_required
def admin_student_verification():
    if session.get("role") != "admin": return "Admin only", 403
    if request.method == "POST":
        action=request.form.get("action","save")
        roll_no=request.form.get("roll_no","").strip().upper()
        branch_code=request.form.get("branch_code","").strip().upper()
        branch_name=request.form.get("branch_name","").strip()
        if action == "delete":
            with db() as con: con.execute("DELETE FROM student_records WHERE id=?", (request.form.get("record_id", type=int),))
            flash("Student verification record deleted.")
        elif not re.fullmatch(r"[A-Z0-9/-]{2,20}",roll_no) or not re.fullmatch(r"[A-Z0-9-]{2,12}",branch_code) or not branch_name or len(branch_name)>80:
            flash("Valid Roll Number, Branch Code aur Branch Name enter karein.")
        else:
            with db() as con:
                con.execute("INSERT INTO student_records(roll_no,branch_code,branch_name,created_at) VALUES(?,?,?,?) ON CONFLICT(roll_no) DO UPDATE SET branch_code=excluded.branch_code, branch_name=excluded.branch_name",(roll_no,branch_code,branch_name,datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            flash("Student record saved.")
        return redirect(url_for("admin_student_verification"))
    with db() as con:
        records=con.execute("SELECT id,roll_no,branch_code,branch_name,created_at FROM student_records ORDER BY roll_no LIMIT 1000").fetchall()
        total=con.execute("SELECT COUNT(*) n FROM student_records").fetchone()["n"]
    body="""<div class="card"><h1>Student Verification</h1><p>College records ke hisaab se Roll Number aur Branch Code add/update karein.</p><form method="post"><label>College Roll Number</label><input name="roll_no" required maxlength="20"><label>Branch Code</label><input name="branch_code" required maxlength="12" placeholder="e.g. ECE"><label>Branch Name</label><input name="branch_name" required maxlength="80"><button name="action" value="save">Save / Update Student</button></form><p><b>Total verified records:</b> {{total}}</p><div style="overflow-x:auto"><table><tr><th>Roll Number</th><th>Branch Code</th><th>Branch Name</th><th>Action</th></tr>{% for r in records %}<tr><td>{{r.roll_no}}</td><td>{{r.branch_code}}</td><td>{{r.branch_name}}</td><td><form method="post"><input type="hidden" name="record_id" value="{{r.id}}"><button name="action" value="delete">Delete</button></form></td></tr>{% else %}<tr><td colspan="4">No records added yet.</td></tr>{% endfor %}</table></div><p class="muted">Official college record se check karke hi student add karein.</p><a class="btn" href="/admin/dashboard">Back to Admin Dashboard</a></div>"""
    return render_template_string(STYLE+NAV+"<div class=wrap>"+body+"</div>",records=records,total=total)

@app.route("/admin/assign/<int:cid>", methods=["POST"])
@login_required
def assign_complaint(cid):
    if session.get("role") != "admin":
        return "College management access required.", 403
    staff_id=request.form.get("staff_id","").strip()
    with db() as con:
        complaint=con.execute("SELECT id FROM complaints WHERE id=?",(cid,)).fetchone()
        if not complaint: return "Complaint not found",404
        if staff_id:
            staff=con.execute("SELECT id FROM users WHERE id=? AND role='staff'",(staff_id,)).fetchone()
            if not staff:
                flash("Please select a valid staff account.")
                return redirect(url_for("admin_dashboard"))
        con.execute("UPDATE complaints SET assigned_staff_id=? WHERE id=?",(int(staff_id) if staff_id else None,cid))
        if staff_id:
            con.execute("INSERT INTO notifications(user_id,title,body,target_url,created_at) VALUES(?,?,?,?,?)", (int(staff_id),"नई शिकायत असाइन हुई", "Complaint #"+str(cid)+" आपको असाइन की गई है।", "/dashboard", datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    flash("Complaint assignment updated.")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/create-staff", methods=["GET","POST"])
@login_required
@staff_required
def create_staff():
    if session["role"]!="admin": return "Admin only",403
    if request.method=="POST":
        try:
            with db() as con:
                con.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",(request.form["username"],generate_password_hash(request.form["password"]),"staff"))
            flash("Staff account created.")
        except sqlite3.IntegrityError: flash("Username already exists.")
    return page("Create Staff", """<div class="card"><h2>Create Staff Login</h2><form method="post"><label>Username</label><input name="username" required><label>Password</label><input name="password" type="password" minlength="8" required><button>Create staff</button></form></div>""")


@app.route("/staff/work-panel")
@login_required
def staff_work_panel():
    if session.get("role") != "staff":
        return "Staff account required.", 403
    selected_status = request.args.get("status", "All")
    if selected_status not in ["All"] + STATUSES:
        selected_status = "All"
    with db() as con:
        counts = {st: con.execute(
            "SELECT COUNT(*) n FROM complaints WHERE assigned_staff_id=? AND status=?",
            (session["user_id"], st)).fetchone()["n"] for st in STATUSES}
        total = con.execute(
            "SELECT COUNT(*) n FROM complaints WHERE assigned_staff_id=?",
            (session["user_id"],)).fetchone()["n"]
        if selected_status == "All":
            rows = con.execute("""SELECT c.*,u.username FROM complaints c
                JOIN users u ON u.id=c.user_id
                WHERE c.assigned_staff_id=? ORDER BY
                CASE c.priority WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END,
                c.id DESC""", (session["user_id"],)).fetchall()
        else:
            rows = con.execute("""SELECT c.*,u.username FROM complaints c
                JOIN users u ON u.id=c.user_id
                WHERE c.assigned_staff_id=? AND c.status=? ORDER BY c.id DESC""",
                (session["user_id"], selected_status)).fetchall()
    body = """<div class="card">
      <h1>🧰 Staff Work Panel</h1>
      <p class="muted">आपको Admin द्वारा दी गई शिकायतें यहाँ दिखाई देंगी। काम की जानकारी अपडेट करने के लिए किसी शिकायत को खोलें।</p>
      <div class="grid">
        <div class="card"><h2>{{total}}</h2><span class="muted">कुल असाइन काम</span></div>
        <div class="card"><h2>{{counts.get('Submitted',0)}}</h2><span class="muted">नए काम</span></div>
        <div class="card"><h2>{{counts.get('In Progress',0)}}</h2><span class="muted">काम जारी</span></div>
        <div class="card"><h2>{{counts.get('Resolved',0)}}</h2><span class="muted">पूरे हुए</span></div>
      </div>
    </div>
    <div class="card">
      <h2>मेरे असाइन किए गए काम</h2>
      <form method="get" class="actions" style="align-items:center;margin-bottom:14px">
        <label for="status">काम की स्थिति:</label>
        <select id="status" name="status" style="max-width:220px;margin:0">
          {% for st in ['All']+statuses %}<option value="{{st}}" {% if st==selected_status %}selected{% endif %}>{{st}}</option>{% endfor %}
        </select>
        <button type="submit">Filter</button>
        <a class="btn" href="{{url_for('staff_work_panel')}}">सभी काम</a>
      </form>
      {% if rows %}
      <div style="overflow-x:auto"><table style="min-width:760px">
        <thead><tr><th>ID</th><th>शिकायत</th><th>छात्र</th><th>स्थान</th><th>Priority</th><th>Status</th><th>Updated</th><th>Action</th></tr></thead>
        <tbody>{% for c in rows %}
        <tr><td>#{{c.id}}</td><td>{{c.title}}</td><td>{{c.username}}<br><small>{{c.roll_no or 'Roll no. नहीं'}}</small></td><td>{{c.location or '—'}}</td><td>{{c.priority}}</td><td><span class="pill">{{c.status}}</span></td><td>{{c.updated_at or c.created_at}}</td><td><a class="btn" href="{{url_for('detail',cid=c.id)}}">काम खोलें / Update</a></td></tr>
        {% endfor %}</tbody>
      </table></div>
      {% else %}<p>इस स्थिति में कोई असाइन किया गया काम नहीं है। Admin से शिकायत असाइन करवाएँ।</p>{% endif %}
    </div>"""
    return page("Staff Work Panel", body).replace("<div class='wrap'>", "<div class='wrap'>", 1)


@app.route("/staff/location")
@login_required
def staff_location():
    if session.get("role") != "staff": return "Staff account required.", 403
    body = """<div class="card"><h2>Staff Duty Location</h2>
    <p>Location sharing केवल आपकी अनुमति से चलेगी। इसे ड्यूटी के समय चालू करें और काम के बाद बंद करें।</p>
    <p id="loc-status">स्थिति: Sharing OFF</p>
    <button type="button" onclick="startSharing()">Start Location Sharing</button>
    <button type="button" style="background:#b42318" onclick="stopSharing()">Stop Sharing</button>
    <p class="muted">Admin को केवल sharing चालू रहने पर latest location दिखेगी।</p></div>
    <script>
    let watchId=null;
    function startSharing(){
      if(!navigator.geolocation){document.getElementById('loc-status').textContent='GPS उपलब्ध नहीं है';return;}
      if(watchId!==null)return;
      document.getElementById('loc-status').textContent='GPS permission का इंतज़ार…';
      watchId=navigator.geolocation.watchPosition(async p=>{
        try{
          const r=await fetch('/api/staff/location',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({latitude:p.coords.latitude,longitude:p.coords.longitude})});
          if(!r.ok)throw new Error();
          document.getElementById('loc-status').textContent='Sharing ON — Last update '+new Date().toLocaleTimeString();
        }catch(e){document.getElementById('loc-status').textContent='Location save नहीं हुई; Internet जाँचें';}
      },e=>{document.getElementById('loc-status').textContent='GPS permission/लोकेशन error: '+e.message;watchId=null;},{enableHighAccuracy:true,maximumAge:10000,timeout:20000});
    }
    async function stopSharing(){
      if(watchId!==null)navigator.geolocation.clearWatch(watchId);
      watchId=null;
      await fetch('/api/staff/location/stop',{method:'POST'});
      document.getElementById('loc-status').textContent='Sharing OFF';
    }
    </script>"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>")

@app.route("/api/staff/location", methods=["POST"])
@login_required
def save_staff_location():
    if session.get("role") != "staff": return jsonify({"error":"Staff only"}),403
    data=request.get_json(silent=True) or {}
    try:
        lat=float(data.get("latitude")); lon=float(data.get("longitude"))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180): raise ValueError()
    except (TypeError,ValueError):
        return jsonify({"error":"Invalid coordinates"}),400
    now=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db() as con:
        con.execute("""INSERT INTO staff_locations(staff_id,latitude,longitude,sharing,updated_at)
          VALUES(?,?,?,?,?) ON CONFLICT(staff_id) DO UPDATE SET latitude=excluded.latitude,
          longitude=excluded.longitude,sharing=1,updated_at=excluded.updated_at""",
          (session["user_id"],str(lat),str(lon),1,now))
    return jsonify({"ok":True})

@app.route("/api/staff/location/stop", methods=["POST"])
@login_required
def stop_staff_location():
    if session.get("role") != "staff": return jsonify({"error":"Staff only"}),403
    with db() as con:
        con.execute("""INSERT INTO staff_locations(staff_id,sharing,updated_at) VALUES(?,0,?)
          ON CONFLICT(staff_id) DO UPDATE SET sharing=0,updated_at=excluded.updated_at""",
          (session["user_id"],datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    return jsonify({"ok":True})

@app.route("/admin/staff-tracking")
@login_required
def admin_staff_tracking():
    if session.get("role") != "admin": return "Admin only",403
    body = """<div class="card"><h2>Staff Location Tracking</h2>
    <p class="muted">यहाँ केवल उन Staff की location दिखेगी जिन्होंने स्वयं sharing चालू की है।</p>
    <div id="staff-list">Loading…</div></div>
    <script>
    async function refreshStaff(){
      const box=document.getElementById('staff-list');
      try{
        const r=await fetch('/api/admin/staff-locations'); if(!r.ok)throw new Error();
        const d=await r.json();
        if(!d.staff.length){box.textContent='कोई Staff account नहीं मिला।';return;}
        box.innerHTML='<div style="overflow-x:auto"><table><tr><th>Staff</th><th>Status</th><th>Last update</th><th>Map</th></tr>'+
          d.staff.map(x=>'<tr><td>'+safe(x.username)+'</td><td>'+(x.sharing?'Sharing ON':'OFF')+'</td><td>'+safe(x.updated_at||'—')+'</td><td>'+(x.sharing&&x.latitude&&x.longitude?'<a target="_blank" rel="noopener" href="https://www.google.com/maps?q='+encodeURIComponent(x.latitude+','+x.longitude)+'">Open Map</a>':'—')+'</td></tr>').join('')+'</table></div>';
      }catch(e){box.textContent='Location list लोड नहीं हुई।';}
    }
    function safe(v){return String(v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
    refreshStaff();setInterval(refreshStaff,15000);
    </script>"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>")

@app.route("/api/admin/staff-locations")
@login_required
def get_staff_locations():
    if session.get("role") != "admin": return jsonify({"error":"Admin only"}),403
    with db() as con:
        rows=con.execute("""SELECT u.username,l.latitude,l.longitude,l.sharing,l.updated_at
          FROM users u LEFT JOIN staff_locations l ON l.staff_id=u.id
          WHERE u.role='staff' ORDER BY u.username""").fetchall()
    return jsonify({"staff":[dict(r) for r in rows]})


@app.route("/notices")
@login_required
def notice_board():
    with db() as con:
        notices=con.execute("SELECT n.id,n.title,n.body,n.created_at,n.updated_at,u.username AS author FROM college_notices n LEFT JOIN users u ON u.id=n.created_by ORDER BY n.id DESC LIMIT 100").fetchall()
    body="""<div class="card"><h1>📢 College Notice Board</h1><p class="muted">कॉलेज के महत्वपूर्ण नोटिस और घोषणाएँ।</p>
    {% if session.get('role')=='admin' %}<a class="btn" href="{{url_for('manage_notices')}}">+ नया नोटिस पोस्ट करें</a>{% endif %}
    {% for n in notices %}<article style="border:1px solid #dce5f2;border-radius:12px;padding:16px;margin:14px 0"><h2>{{n.title}}</h2><p style="white-space:pre-wrap">{{n.body}}</p><small>Posted: {{n.created_at}}{% if n.author %} · {{n.author}}{% endif %}</small>
    {% if session.get('role')=='admin' %}<div class="actions" style="margin-top:12px"><a class="btn" href="{{url_for('manage_notices',edit=n.id)}}">Edit</a><form method="post" action="{{url_for('delete_notice',nid=n.id)}}" onsubmit="return confirm('इस नोटिस को हटाएँ?')"><button style="background:#b42318">Delete</button></form></div>{% endif %}</article>
    {% else %}<p>अभी कोई नोटिस पोस्ट नहीं किया गया है।</p>{% endfor %}</div>"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>",notices=notices)

@app.route("/admin/notices", methods=["GET","POST"])
@login_required
def manage_notices():
    if session.get("role")!="admin": return "Admin only",403
    edit_id=request.args.get("edit",type=int)
    if request.method=="POST":
        title=request.form.get("title","").strip(); body=request.form.get("body","").strip(); nid=request.form.get("notice_id",type=int)
        if not title or not body or len(title)>180 or len(body)>10000:
            flash("Title और notice text भरें (title 180 और text 10000 अक्षर तक)।")
        else:
            now=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with db() as con:
                if nid: con.execute("UPDATE college_notices SET title=?,body=?,updated_at=? WHERE id=?",(title,body,now,nid))
                else: con.execute("INSERT INTO college_notices(title,body,created_by,created_at) VALUES(?,?,?,?)",(title,body,session["user_id"],now))
            flash("Notice save हो गया।"); return redirect(url_for("notice_board"))
    with db() as con: current=con.execute("SELECT * FROM college_notices WHERE id=?",(edit_id,)).fetchone() if edit_id else None
    body="""<div class="card"><h1>{{'नोटिस अपडेट करें' if current else 'नया नोटिस पोस्ट करें'}}</h1><form method="post"><input type="hidden" name="notice_id" value="{{current.id if current else ''}}"><label>Notice Title</label><input name="title" maxlength="180" required value="{{current.title if current else ''}}"><label>Notice Details</label><textarea name="body" rows="8" maxlength="10000" required>{{current.body if current else ''}}</textarea><button>Save Notice</button> <a class="btn" href="{{url_for('notice_board')}}">Cancel</a></form></div>"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>",current=current)

@app.route("/admin/notices/<int:nid>/delete",methods=["POST"])
@login_required
def delete_notice(nid):
    if session.get("role")!="admin": return "Admin only",403
    with db() as con: con.execute("DELETE FROM college_notices WHERE id=?",(nid,))
    flash("Notice हटा दिया गया।"); return redirect(url_for("notice_board"))

@app.route("/search")
@login_required
def advanced_search():
    q=request.args.get("q","").strip()[:100]; status=request.args.get("status","All"); category=request.args.get("category","All")
    if status not in ["All"]+STATUSES: status="All"
    if category not in ["All"]+CATEGORIES: category="All"
    clauses=[]; params=[]
    if q:
        if q.isdigit():
            clauses.append("(CAST(c.id AS TEXT)=? OR c.roll_no LIKE ? OR c.title LIKE ? OR c.description LIKE ?)")
            params.extend([q,"%"+q+"%","%"+q+"%","%"+q+"%"])
        else:
            clauses.append("(c.roll_no LIKE ? OR c.title LIKE ? OR c.description LIKE ? OR c.location LIKE ? OR c.branch LIKE ?)")
            params.extend(["%"+q+"%"]*5)
    if status!="All": clauses.append("c.status=?"); params.append(status)
    if category!="All": clauses.append("c.category=?"); params.append(category)
    if session.get("role")=="student": clauses.append("c.user_id=?"); params.append(session["user_id"])
    elif session.get("role")=="staff": clauses.append("c.assigned_staff_id=?"); params.append(session["user_id"])
    where=(" WHERE "+" AND ".join(clauses)) if clauses else ""
    with db() as con:
        rows=con.execute("SELECT c.id,c.title,c.category,c.priority,c.location,c.roll_no,c.branch,c.status,c.created_at FROM complaints c"+where+" ORDER BY c.id DESC LIMIT 200",tuple(params)).fetchall()
    body="""<div class="card"><h1>🔎 Advanced Complaint Search</h1><form method="get"><label>Complaint ID / Roll Number / Title / Keyword / Branch / Location</label><input name="q" value="{{q}}" placeholder="जैसे 102, roll no या fan repair"><div class="grid"><div><label>Status</label><select name="status">{% for x in ['All']+statuses %}<option {% if x==status %}selected{% endif %}>{{x}}</option>{% endfor %}</select></div><div><label>Category</label><select name="category">{% for x in ['All']+categories %}<option {% if x==category %}selected{% endif %}>{{x}}</option>{% endfor %}</select></div></div><button>Search</button> <a class="btn" href="{{url_for('advanced_search')}}">Clear</a></form><p class="muted">{{rows|length}} result(s), maximum 200.</p><div style="overflow-x:auto"><table style="min-width:720px"><tr><th>ID</th><th>Complaint</th><th>Roll No</th><th>Branch</th><th>Category</th><th>Location</th><th>Status</th><th>Open</th></tr>{% for c in rows %}<tr><td>#{{c.id}}</td><td>{{c.title}}</td><td>{{c.roll_no or '—'}}</td><td>{{c.branch or '—'}}</td><td>{{c.category}}</td><td>{{c.location or '—'}}</td><td>{{c.status}}</td><td><a href="{{url_for('detail',cid=c.id)}}">View</a></td></tr>{% else %}<tr><td colspan="8">कोई शिकायत नहीं मिली।</td></tr>{% endfor %}</table></div></div>"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>",q=q,status=status,category=category,rows=rows,statuses=STATUSES,categories=CATEGORIES)


@app.route("/qr-complaint")
def qr_complaint():
    target=request.url_root.rstrip("/") + url_for("new_complaint")
    qr="https://api.qrserver.com/v1/create-qr-code/?size=280x280&data="+urlparse.quote(target,safe="")
    return render_template_string(STYLE+NAV+"<div class='wrap'><div class='card'><h1>QR Code Complaint</h1><p>QR scan करके सीधे complaint form खोलें।</p><img alt='Complaint form QR code' width='280' height='280' src='"+qr+"'><p><a class='btn' href='"+target+"'>Open Complaint Form</a></p><small>QR image external service से load होती है।</small></div></div>")

@app.route("/complaint/<int:cid>/timeline")
@login_required
def complaint_timeline(cid):
    with db() as con:
        c=con.execute("SELECT id,user_id,title,assigned_staff_id FROM complaints WHERE id=?",(cid,)).fetchone()
        if not c: return "Complaint not found",404
        if session.get("role")=="student" and c["user_id"]!=session["user_id"]: return "Forbidden",403
        if session.get("role")=="staff" and c["assigned_staff_id"]!=session["user_id"]: return "Forbidden",403
        events=con.execute("SELECT status,note,created_at FROM complaint_timeline WHERE complaint_id=? ORDER BY id",(cid,)).fetchall()
    body="<div class='card'><h1>Complaint #{{c.id}} Timeline</h1><h3>{{c.title}}</h3>{% for e in events %}<div style='border-left:4px solid #1769e8;padding:10px 16px;margin:12px 0;background:#f4f7fc;border-radius:8px'><b>{{e.status}}</b><p>{{e.note or 'Status updated'}}</p><small>{{e.created_at}}</small></div>{% else %}<p>Timeline अभी उपलब्ध नहीं है।</p>{% endfor %}</div>"
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>",c=c,events=events)

@app.route("/feedback", methods=["GET","POST"])
@login_required
def feedback():
    if request.method=="POST":
        raw=request.form.get("complaint_id","").strip()
        cid=int(raw) if raw.isdigit() else None
        rating=request.form.get("rating",type=int)
        comments=request.form.get("comments","").strip()
        with db() as con:
            if cid:
                owned=con.execute("SELECT id,user_id FROM complaints WHERE id=?",(cid,)).fetchone()
                if not owned or (session.get("role")=="student" and owned["user_id"]!=session["user_id"]): return "Forbidden",403
            if rating not in (1,2,3,4,5):
                flash("कृपया 1 से 5 के बीच rating चुनें।")
            else:
                con.execute("INSERT INTO student_feedback(user_id,complaint_id,rating,comments,created_at) VALUES(?,?,?,?,?)",(session["user_id"],cid,rating,comments,datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                flash("Feedback submit हो गया।")
                return redirect(url_for("dashboard"))
    return page("Student Feedback","""<div class="card"><h2>Student Feedback</h2><form method="post"><label>Complaint ID (optional)</label><input name="complaint_id" type="number" min="1" value="{{request.args.get('cid','')}}"><label>Rating</label><select name="rating" required><option value="">Select rating</option>{% for n in range(1,6) %}<option value="{{n}}">{{n}} / 5</option>{% endfor %}</select><label>Comments</label><textarea name="comments" rows="4" maxlength="1000"></textarea><button>Submit Feedback</button></form></div>""")

@app.route("/admin/advanced")
@login_required
def advanced_admin_dashboard():
    if session.get("role")!="admin": return "Admin only",403
    with db() as con:
        total=con.execute("SELECT COUNT(*) n FROM complaints").fetchone()["n"]
        counts={st:con.execute("SELECT COUNT(*) n FROM complaints WHERE status=?",(st,)).fetchone()["n"] for st in STATUSES}
        categories=con.execute("SELECT category,COUNT(*) n FROM complaints GROUP BY category ORDER BY n DESC").fetchall()
        overdue=con.execute("SELECT COUNT(*) n FROM complaints WHERE due_at IS NOT NULL AND due_at < ? AND status NOT IN ('Resolved','Rejected')",(datetime.now().strftime("%Y-%m-%d"),)).fetchone()["n"]
        feedback_rows=con.execute("SELECT f.rating,f.comments,f.created_at,u.username FROM student_feedback f JOIN users u ON u.id=f.user_id ORDER BY f.id DESC LIMIT 30").fetchall()
        average=con.execute("SELECT AVG(rating) n FROM student_feedback").fetchone()["n"]
    body="""<div class="wrap"><div class="card"><h1>Advanced Admin Dashboard</h1><p>Complaint overview and student feedback.</p><div class="grid"><div class="card"><h2>{{total}}</h2>Total Complaints</div>{% for st,n in counts.items() %}<div class="card"><h2>{{n}}</h2>{{st}}</div>{% endfor %}<div class="card"><h2>{{'%.1f'|format(average or 0)}}</h2>Average Feedback / 5</div></div></div><div class="card"><h2>Smart Analytics</h2><p><b>{{overdue}}</b> overdue open complaints · Status-wise overview above.</p><h2>Category Analysis</h2>{% for x in categories %}<p><b>{{x.category or 'Other'}}</b> — {{x.n}}</p><div style="height:9px;background:#e7edf7;border-radius:8px;overflow:hidden"><div style="height:9px;width:{{(x.n*100/total) if total else 0}}%;background:#1769e8"></div></div>{% else %}<p>No complaints yet.</p>{% endfor %}</div><div class="card"><h2>Student Feedback</h2>{% for f in feedback_rows %}<p><b>{{f.username}}</b> — {{f.rating}}/5 · {{f.created_at}}<br>{{f.comments}}</p><hr>{% else %}<p>अभी feedback नहीं आया है।</p>{% endfor %}</div></div>"""
    return render_template_string(STYLE+NAV+body,total=total,counts=counts,categories=categories,feedback_rows=feedback_rows,average=average,overdue=overdue)

@app.route("/language/<lang>")
def set_language(lang):
    if lang not in ("hi","en"): lang="en"
    session["lang"]=lang
    return redirect(request.referrer or url_for("home"))

@app.route("/admin/backup.json")
@login_required
def download_backup():
    if session.get("role")!="admin": return "Admin only",403
    tables=["complaints","student_records","complaint_timeline","student_feedback","notifications","college_notices","staff_locations"]
    backup={"product":"CampusFix AI","created_at":datetime.now().isoformat(),"tables":{}}
    with db() as con:
        for table in tables:
            rows=con.execute("SELECT * FROM "+table).fetchall()
            backup["tables"][table]=[dict(row) for row in rows]
    payload=json.dumps(backup,ensure_ascii=False,indent=2,default=str).encode("utf-8")
    return Response(payload,mimetype="application/json",headers={"Content-Disposition":"attachment; filename=campusfix-backup.json"})

@app.route("/export.xlsx")
@login_required
def export_excel():
    if session.get("role")!="admin": return "Admin only",403
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    with db() as con:
        rows=con.execute("SELECT id,title,description,category,priority,location,roll_no,branch,status,created_at,updated_at FROM complaints ORDER BY id DESC").fetchall()
        feedback_rows=con.execute("SELECT complaint_id,rating,comments,created_at FROM student_feedback ORDER BY id DESC").fetchall()
    wb=Workbook(); ws=wb.active; ws.title="Complaints"
    ws.append(["ID","Title","Description","Category","Priority","Location","Roll No","Branch","Status","Created","Updated"])
    for cell in ws[1]:
        cell.font=Font(bold=True,color="FFFFFF"); cell.fill=PatternFill("solid",fgColor="123D83")
    for row in rows: ws.append([row[k] for k in ["id","title","description","category","priority","location","roll_no","branch","status","created_at","updated_at"]])
    ws2=wb.create_sheet("Feedback"); ws2.append(["Complaint ID","Rating","Comments","Created"])
    for row in feedback_rows: ws2.append([row[k] for k in ["complaint_id","rating","comments","created_at"]])
    for sheet in wb.worksheets:
        sheet.freeze_panes="A2"; sheet.auto_filter.ref=sheet.dimensions
        for col in sheet.columns:
            letter=col[0].column_letter
            sheet.column_dimensions[letter].width=min(42,max(14,max(len(str(c.value or "")) for c in col)+2))
    output=io.BytesIO(); wb.save(output); output.seek(0)
    return Response(output.getvalue(),mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename=campusfix_report.xlsx"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",5000)), debug=False)
