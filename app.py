import os, sqlite3, secrets, csv, io, smtplib, re, base64
import urllib.request as urlrequest
import urllib.parse as urlparse
from datetime import datetime
from functools import wraps
from email.message import EmailMessage
from flask import Flask, request, redirect, url_for, session, flash, render_template, render_template_string, send_from_directory, Response
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "campusfix.db")
UPLOAD_DIR = os.path.join(APP_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-before-deploying")
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
ALLOWED = {"png", "jpg", "jpeg", "webp"}

CATEGORIES = ["Electrical", "Water", "Cleanliness", "Classroom", "Furniture", "Internet/IT", "Other"]
STATUSES = ["Submitted", "In Progress", "Resolved", "Rejected"]

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, role TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS complaints(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, title TEXT, description TEXT,
            category TEXT, priority TEXT, location TEXT, latitude TEXT, longitude TEXT,
            photo TEXT, repair_photo TEXT, status TEXT DEFAULT 'Submitted',
            staff_note TEXT DEFAULT '', created_at TEXT, updated_at TEXT, phone TEXT)""")
        # Safe migration for databases created before phone collection was added.
        complaint_columns = [row["name"] for row in con.execute("PRAGMA table_info(complaints)").fetchall()]
        if "phone" not in complaint_columns:
            con.execute("ALTER TABLE complaints ADD COLUMN phone TEXT")
        if not con.execute("SELECT id FROM users WHERE username='admin'").fetchone():
            con.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                        ("admin", generate_password_hash(os.environ.get("ADMIN_PASSWORD", "ChangeMe123!")), "admin"))

init_db()

def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return fn(*a, **kw)
    return wrapper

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
</style>
"""
NAV = """<nav><div><b>CampusFix AI</b> <small style="color:#dbeafe">Report it • Prioritize it • Fix it</small></div>
<div>{% if session.get('user_id') %}<a href="{{url_for('dashboard')}}">Dashboard</a>{% if session.get('role') == 'admin' %}<a href="{{url_for('admin_dashboard')}}">Admin Dashboard</a>{% endif %}<a href="{{url_for('new_complaint')}}">New Complaint</a>{% if session.get('role') in ['admin','staff'] %}<a href="{{url_for('export_csv')}}">Export CSV</a>{% endif %}<a href="{{url_for('logout')}}">Logout</a>{% else %}<a href="{{url_for('login')}}">Login</a><a href="{{url_for('register')}}">Register</a>{% endif %}</div></nav>"""
def page(title, body):
    return render_template_string("<!doctype html><title>"+title+"</title>"+STYLE+NAV+
        "<div class='wrap'>{% with msgs=get_flashed_messages() %}{% for m in msgs %}<div class='alert'>{{m}}</div>{% endfor %}{% endwith %}"+body+"</div>")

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
            flash("Username must be 3+ characters and password 8+ characters.")
        else:
            try:
                with db() as con:
                    con.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                                (username,generate_password_hash(password),"student"))
                flash("Account created. Please log in.")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError: flash("Username already exists.")
    return page("Register", """<div class="card"><h2>Create Student Account</h2><form method="post"><label>Username</label><input name="username" required minlength="3"><label>Password (8+ characters)</label><input name="password" type="password" required minlength="8"><button>Create account</button></form></div>""")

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
            if user and user["username"]=="admin" and env_admin_password and secrets.compare_digest(password, env_admin_password):
                valid=True
                con.execute("UPDATE users SET password=? WHERE id=?",
                            (generate_password_hash(env_admin_password), user["id"]))
        if user and valid:
            session.clear()
            session.update(user_id=user["id"],username=user["username"],role=user["role"])
            return redirect(url_for("dashboard"))
        flash("Invalid username or password. Check username spelling and password, then try again.")
    return page("Login", """<div class="card"><h2>Login</h2><form method="post"><label>Username</label><input name="username" required><label>Password</label><input name="password" type="password" required><button>Login</button></form><p class="muted">First-time admin: username <b>admin</b>; set ADMIN_PASSWORD before deployment.</p></div>""")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("home"))

@app.route("/admin/dashboard")
@login_required
def admin_dashboard():
    if session.get("role") != "admin":
        flash("Admin access required.")
        return redirect(url_for("dashboard"))
    with db() as con:
        rows=con.execute("SELECT c.*,u.username FROM complaints c JOIN users u ON u.id=c.user_id ORDER BY c.id DESC").fetchall()
    body="<div class='card'><h1>Admin Dashboard</h1><h2>All Student Complaints</h2>{% for c in rows %}<p>#{{c.id}} — {{c.username}} — {{c.title}} — {{c.status}} <a href='{{url_for(\"detail\",cid=c.id)}}'>View</a></p>{% else %}<p>No complaints yet.</p>{% endfor %}</div>"
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>",rows=rows)

@app.route("/dashboard")
@login_required
def dashboard():
    if session.get("role") == "admin":
        return redirect(url_for("admin_dashboard"))
    with db() as con:
        if session["role"] in ("admin","staff"):
            rows=con.execute("""SELECT c.*,u.username FROM complaints c JOIN users u ON u.id=c.user_id ORDER BY c.id DESC""").fetchall()
            counts={s:con.execute("SELECT COUNT(*) n FROM complaints WHERE status=?",(s,)).fetchone()["n"] for s in STATUSES}
        else:
            rows=con.execute("SELECT * FROM complaints WHERE user_id=? ORDER BY id DESC",(session["user_id"],)).fetchall()
            counts={}
    body="""<div class="card"><h1>Dashboard</h1><p>Welcome, {{session.username}} ({{session.role}})</p>
    {% if counts %}<div class="grid">{% for k,v in counts.items() %}<div class="card"><h2>{{v}}</h2><span>{{k}}</span></div>{% endfor %}</div>{% endif %}
    <a class="btn" href="{{url_for('new_complaint')}}">+ Submit Complaint</a></div>
    <div class="card"><h2>{% if session.role in ['admin','staff'] %}All Complaints{% else %}My Complaints{% endif %}</h2>
    {% if rows %}<table><tr><th>ID</th><th>Title</th><th>Category</th><th>Priority</th><th>Status</th><th>Created</th><th></th></tr>
    {% for c in rows %}<tr><td>#{{c.id}}</td><td>{{c.title}}</td><td>{{c.category}}</td><td>{{c.priority}}</td><td><span class="pill">{{c.status}}</span></td><td>{{c.created_at}}</td><td><a href="{{url_for('detail',cid=c.id)}}">View</a></td></tr>{% endfor %}</table>{% else %}<p>No complaints yet.</p>{% endif %}</div>"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>", rows=rows, counts=counts)

@app.route("/complaint/new", methods=["GET","POST"])
@login_required
def new_complaint():
    if request.method=="POST":
        title=request.form.get("title","").strip(); desc=request.form.get("description","").strip()
        phone=re.sub(r"\D","",request.form.get("phone",""))
        sms_consent=request.form.get("sms_consent")=="yes"
        if not title or not desc:
            flash("Please enter title and description.")
        elif not re.fullmatch(r"[6-9][0-9]{9}",phone):
            flash("Please enter a valid 10-digit Indian mobile number.")
        elif not sms_consent:
            flash("Please confirm consent to receive complaint status SMS updates.")
        else:
            category=request.form.get("category") or classify(title+" "+desc)
            priority=request.form.get("priority","Medium")
            if priority not in ("Low","Medium","High"): priority="Medium"
            photo=save_image(request.files.get("photo"))
            now=datetime.now().strftime("%Y-%m-%d %H:%M")
            with db() as con:
                cur=con.execute("""INSERT INTO complaints(user_id,title,description,category,priority,location,latitude,longitude,photo,created_at,updated_at,phone)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",(session["user_id"],title,desc,category,priority,request.form.get("location",""),request.form.get("latitude",""),request.form.get("longitude",""),photo,now,now,phone))
                cid=cur.lastrowid
            try: send_notification("New CampusFix complaint #"+str(cid),title+"\n"+desc)
            except Exception: pass
            sms_sent=send_sms(phone,"CampusFix: Your complaint #"+str(cid)+" has been submitted. We will SMS you when its status changes.")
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
    <script>function getLocation(){const m=document.getElementById('gpsmsg');if(!navigator.geolocation){m.textContent='GPS not supported';return;}navigator.geolocation.getCurrentPosition(p=>{document.getElementById('lat').value=p.coords.latitude;document.getElementById('lon').value=p.coords.longitude;m.textContent='Location captured';},()=>m.textContent='Location permission denied or unavailable.');}</script>""").replace if False else page("New Complaint", """<div class="card"><h2>Submit a Complaint</h2><form method="post" enctype="multipart/form-data"><label>Problem title</label><input name="title" required><label>Description</label><textarea name="description" rows="4" required></textarea><label>Mobile number (10 digits)</label><input name="phone" type="tel" inputmode="numeric" pattern="[6-9][0-9]{9}" maxlength="10" minlength="10" placeholder="Enter your 10-digit mobile number" required><label><input type="checkbox" name="sms_consent" value="yes" required style="width:auto;margin-right:8px">I agree to receive SMS about this complaint and its status updates.</label><small>Your number will be used only for complaint-related updates.</small><label>Category</label><select name="category"><option value="">Auto Detect</option>{% for c in categories %}<option>{{c}}</option>{% endfor %}</select><label>Priority</label><select name="priority"><option>Low</option><option selected>Medium</option><option>High</option></select><label>Campus location / building</label><input name="location"><input type="hidden" name="latitude" id="lat"><input type="hidden" name="longitude" id="lon"><button type="button" onclick="getLocation()">Capture GPS location</button> <small id="gpsmsg">GPS optional; browser permission required.</small><label>Problem photo (max 8 MB)</label><input type="file" name="photo" accept="image/*" capture="environment"><button>Submit Complaint</button></form></div><script>function getLocation(){let m=document.getElementById('gpsmsg');if(!navigator.geolocation){m.textContent='GPS unavailable';return;}navigator.geolocation.getCurrentPosition(p=>{document.getElementById('lat').value=p.coords.latitude;document.getElementById('lon').value=p.coords.longitude;m.textContent='GPS captured';},()=>m.textContent='GPS permission denied');}</script>""")

@app.route("/complaint/<int:cid>", methods=["GET","POST"])
@login_required
def detail(cid):
    with db() as con:
        c=con.execute("SELECT c.*,u.username FROM complaints c JOIN users u ON u.id=c.user_id WHERE c.id=?",(cid,)).fetchone()
        if not c: return "Complaint not found",404
        if session["role"] not in ("admin","staff") and c["user_id"]!=session["user_id"]: return "Forbidden",403
        if request.method=="POST" and session["role"] in ("admin","staff"):
            status=request.form.get("status","Submitted")
            if status not in STATUSES: status="Submitted"
            repair=save_image(request.files.get("repair_photo"))
            note=request.form.get("staff_note","")
            con.execute("UPDATE complaints SET status=?,staff_note=?,repair_photo=COALESCE(?,repair_photo),updated_at=? WHERE id=?",
                        (status,note,repair,datetime.now().strftime("%Y-%m-%d %H:%M"),cid))
            if status != c["status"] and c["phone"]:
                send_sms(c["phone"],"CampusFix update: Complaint #"+str(cid)+" status is now "+status+". Log in to view details.")
            flash("Complaint updated.")
            return redirect(url_for("detail",cid=cid))
    body="""<div class="card"><h2>Complaint #{{c.id}} — {{c.title}}</h2><p><b>Status:</b> <span class="pill">{{c.status}}</span> &nbsp; <b>Priority:</b> {{c.priority}}</p><p><b>Category:</b> {{c.category}}</p><p><b>Location:</b> {{c.location or 'Not provided'}}</p><p><b>Description:</b><br>{{c.description}}</p><p><b>Submitted by:</b> {{c.username}} | {{c.created_at}}</p>{% if c.latitude and c.longitude %}<p>GPS: {{c.latitude}}, {{c.longitude}}</p>{% endif %}
    {% if c.photo %}<p>Problem photo:<br><img class="preview" src="{{url_for('uploads',name=c.photo)}}"></p>{% endif %}
    {% if c.repair_photo %}<p>Repair photo:<br><img class="preview" src="{{url_for('uploads',name=c.repair_photo)}}"></p>{% endif %}
    {% if c.staff_note %}<p><b>Staff note:</b> {{c.staff_note}}</p>{% endif %}<p class="muted">Last updated: {{c.updated_at}}</p></div>
    {% if session.role in ['admin','staff'] %}<div class="card"><h2>Staff / Admin Update</h2><form method="post" enctype="multipart/form-data"><label>Status</label><select name="status">{% for s in statuses %}<option {% if s==c.status %}selected{% endif %}>{{s}}</option>{% endfor %}</select><label>Staff note</label><textarea name="staff_note">{{c.staff_note}}</textarea><label>After-repair photo</label><input type="file" name="repair_photo" accept="image/*"><button>Save Update</button></form></div>{% endif %}"""
    return render_template_string(STYLE+NAV+"<div class='wrap'>"+body+"</div>",c=c,statuses=STATUSES)

@app.route("/uploads/<name>")
@login_required
def uploads(name):
    return send_from_directory(UPLOAD_DIR, name)

@app.route("/export.csv")
@login_required
@staff_required
def export_csv():
    with db() as con: rows=con.execute("SELECT id,title,description,category,priority,location,status,created_at,updated_at FROM complaints ORDER BY id DESC").fetchall()
    out=io.StringIO(); w=csv.writer(out); w.writerow(rows[0].keys() if rows else ["id","title","description","category","priority","location","status","created_at","updated_at"])
    for r in rows: w.writerow(list(r))
    return Response(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=campusfix_reports.csv"})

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

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",5000)), debug=False)
