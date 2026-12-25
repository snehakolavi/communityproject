import hmac
import os
import secrets
import sqlite3
import sys
import threading
import time
import urllib.request
import uuid
import webbrowser
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BUNDLE_DIR = getattr(sys, '_MEIPASS', BASE_DIR)
DATA_DIR = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else BASE_DIR
INSTANCE_SECRET_FILE = os.path.join(DATA_DIR, '.secret_key')


def _load_or_create_secret_key():
    env_key = os.environ.get('SECRET_KEY')
    if env_key:
        return env_key
    if os.path.exists(INSTANCE_SECRET_FILE):
        with open(INSTANCE_SECRET_FILE, 'r', encoding='utf-8') as f:
            key = f.read().strip()
            if key:
                return key
    key = secrets.token_hex(32)
    with open(INSTANCE_SECRET_FILE, 'w', encoding='utf-8') as f:
        f.write(key)
    return key


app = Flask(
    __name__,
    template_folder=os.path.join(BUNDLE_DIR, 'templates'),
    static_folder=os.path.join(BUNDLE_DIR, 'static'),
)
app.secret_key = _load_or_create_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', '0') == '1',
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    UPLOAD_FOLDER=os.path.join(DATA_DIR, 'static', 'uploads'),
)

DB_PATH = os.environ.get('DATABASE_PATH') or os.path.join(DATA_DIR, 'assets.db')
if not os.path.isabs(DB_PATH):
    DB_PATH = os.path.join(DATA_DIR, DB_PATH)

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp'}

ASSET_TYPES = [
    'Classroom',
    'Computer',
    'Bench',
    'Fan',
    'Light',
    'Water Facility',
    'Toilet',
    'Library',
    'Projector',
    'School Building',
    'Other',
]

ASSET_CONDITIONS = ['Good', 'Needs Repair', 'Damaged']
MAINTENANCE_STATUSES = ['Pending', 'In Progress', 'Completed']
MAINTENANCE_PRIORITIES = ['Low', 'Medium', 'High', 'Critical']

ROLES = [
    'State Admin',
    'District Officer',
    'Headmaster',
    'Teacher',
    'Maintenance Staff',
]

ROLE_CAPABILITIES = {
    'State Admin': {
        'schools_view',
        'schools_add',
        'schools_edit',
        'schools_delete',
        'assets_view',
        'assets_add',
        'assets_edit',
        'assets_delete',
        'maintenance_view',
        'maintenance_add',
        'maintenance_update_status',
        'maintenance_edit',
        'maintenance_delete',
        'verification_view',
        'verification_decide',
        'verification_delete',
        'users_manage',
        'audit_view',
    },
    'District Officer': {
        'schools_view',
        'schools_add',
        'schools_edit',
        'schools_delete',
        'assets_view',
        'assets_add',
        'assets_edit',
        'assets_delete',
        'maintenance_view',
        'maintenance_add',
        'maintenance_update_status',
        'maintenance_edit',
        'maintenance_delete',
        'verification_view',
        'verification_decide',
        'audit_view',
    },
    'Headmaster': {
        'schools_view',
        'schools_add',
        'schools_edit',
        'assets_view',
        'assets_add',
        'assets_edit',
        'assets_delete',
        'maintenance_view',
        'maintenance_add',
        'maintenance_update_status',
        'maintenance_edit',
    },
    'Teacher': {
        'assets_view',
        'maintenance_view',
        'maintenance_add',
    },
    'Maintenance Staff': {
        'maintenance_view',
        'maintenance_update_status',
    },
}

DEFAULT_DEMO_ACCOUNTS = [
    ('admin', 'State Administrator', 'State Admin', 'All Districts', 'demo123'),
    ('district', 'District Education Officer', 'District Officer', 'Bengaluru Urban', 'demo123'),
    ('headmaster', 'School Headmaster', 'Headmaster', 'Mysuru', 'demo123'),
    ('teacher', 'Senior School Teacher', 'Teacher', 'Mysuru', 'demo123'),
    ('staff', 'Field Maintenance Staff', 'Maintenance Staff', 'Bengaluru Urban', 'demo123'),
]


def utc_now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')


def get_connection():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def _table_columns(conn, table_name):
    rows = conn.execute(f'PRAGMA table_info({table_name})').fetchall()
    return {row['name'] for row in rows}


def _ensure_column(conn, table_name, column_name, column_def):
    if column_name not in _table_columns(conn, table_name):
        conn.execute(f'ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}')


def create_database():
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schools (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                school_code TEXT UNIQUE NOT NULL,
                school_name TEXT NOT NULL,
                district TEXT NOT NULL,
                taluk TEXT DEFAULT '',
                village TEXT DEFAULT '',
                address TEXT DEFAULT '',
                headmaster_name TEXT DEFAULT '',
                contact_phone TEXT DEFAULT '',
                created_at TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                district TEXT DEFAULT 'All Districts',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT DEFAULT ''
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                school_name TEXT,
                district TEXT,
                asset_type TEXT,
                quantity INTEGER,
                condition TEXT
            )
        """)
        _ensure_column(conn, 'assets', 'notes', "TEXT DEFAULT ''")
        _ensure_column(conn, 'assets', 'updated_at', "TEXT DEFAULT ''")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS maintenance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                school_name TEXT,
                district TEXT,
                asset_type TEXT,
                description TEXT,
                status TEXT
            )
        """)
        _ensure_column(conn, 'maintenance', 'priority', "TEXT DEFAULT 'Medium'")
        _ensure_column(conn, 'maintenance', 'resolution_notes', "TEXT DEFAULT ''")
        _ensure_column(conn, 'maintenance', 'reported_by', "TEXT DEFAULT ''")
        _ensure_column(conn, 'maintenance', 'updated_by', "TEXT DEFAULT ''")
        _ensure_column(conn, 'maintenance', 'created_at', "TEXT DEFAULT ''")
        _ensure_column(conn, 'maintenance', 'updated_at', "TEXT DEFAULT ''")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS public_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                school_name TEXT,
                village TEXT,
                district TEXT,
                problem_type TEXT,
                photo TEXT,
                description TEXT,
                status TEXT
            )
        """)
        _ensure_column(conn, 'public_reports', 'verified_by', "TEXT DEFAULT ''")
        _ensure_column(conn, 'public_reports', 'verification_notes', "TEXT DEFAULT ''")
        _ensure_column(conn, 'public_reports', 'created_at', "TEXT DEFAULT ''")
        _ensure_column(conn, 'public_reports', 'updated_at', "TEXT DEFAULT ''")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                role TEXT NOT NULL,
                action TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_id TEXT DEFAULT '',
                details TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

        now = utc_now()
        for username, full_name, role, district, raw_password in DEFAULT_DEMO_ACCOUNTS:
            existing = conn.execute(
                'SELECT id FROM users WHERE username = ?', (username,)
            ).fetchone()
            if not existing:
                conn.execute(
                    """
                    INSERT INTO users (username, full_name, password_hash, role, district, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?)
                    """,
                    (username, full_name, generate_password_hash(raw_password), role, district, now),
                )

        # Seed sample schools only when schools table is empty
        school_count = conn.execute('SELECT COUNT(*) FROM schools').fetchone()[0]
        if school_count == 0:
            sample_schools = [
                ('KA-BLR-001', 'GHPS Malleshwaram', 'Bengaluru Urban', 'Bengaluru North', 'Malleshwaram', '8th Cross, Malleshwaram', 'Smt. Kavitha Rao', '080-23341001'),
                ('KA-MYS-002', 'GHS Nanjangud Town', 'Mysuru', 'Nanjangud', 'Nanjangud', 'Station Road, Nanjangud', 'Sri Mahesh Kumar', '08221-226410'),
                ('KA-DWD-003', 'GHPS Vidyagiri', 'Dharwad', 'Dharwad', 'Vidyagiri', 'PB Road, Vidyagiri', 'Smt. Anitha Patil', '0836-2441920'),
            ]
            for code, name, district, taluk, village, address, hm, phone in sample_schools:
                conn.execute(
                    """
                    INSERT INTO schools (school_code, school_name, district, taluk, village, address, headmaster_name, contact_phone, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (code, name, district, taluk, village, address, hm, phone, now, now),
                )

        conn.commit()
    finally:
        conn.close()


def log_audit(conn, action, target_type, target_id='', details=''):
    username = session.get('username', 'public')
    role = session.get('role', 'Public')
    conn.execute(
        """
        INSERT INTO audit_logs (username, role, action, target_type, target_id, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (username, role, action, target_type, str(target_id), details, utc_now()),
    )


def get_csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(32)
    return session['csrf_token']


def has_cap(capability):
    role = session.get('role')
    if not role:
        return False
    return capability in ROLE_CAPABILITIES.get(role, set())


@app.context_processor
def inject_globals():
    return {
        'csrf_token': get_csrf_token,
        'has_cap': has_cap,
        'current_user': session.get('username'),
        'current_full_name': session.get('full_name'),
        'current_role': session.get('role'),
        'current_endpoint': request.endpoint,
        'asset_types': ASSET_TYPES,
        'asset_conditions': ASSET_CONDITIONS,
        'maintenance_statuses': MAINTENANCE_STATUSES,
        'maintenance_priorities': MAINTENANCE_PRIORITIES,
        'roles_list': ROLES,
    }


@app.before_request
def verify_csrf():
    if request.method == 'POST':
        session_token = session.get('csrf_token', '')
        form_token = request.form.get('csrf_token', '')
        if not session_token or not form_token or not hmac.compare_digest(session_token, form_token):
            abort(400, description='Invalid or missing CSRF token. Please refresh the page and try again.')


@app.after_request
def add_security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    return response


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if 'username' not in session:
            flash('Please sign in to access the staff portal.', 'warning')
            return redirect(url_for('login'))
        return fn(*args, **kwargs)

    return wrapper


def capability_required(*capabilities):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if 'username' not in session:
                flash('Please sign in to continue.', 'warning')
                return redirect(url_for('login'))
            user_caps = ROLE_CAPABILITIES.get(session.get('role'), set())
            if not any(cap in user_caps for cap in capabilities):
                abort(403, description='Your role does not have permission to perform this action.')
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def is_valid_image_stream(file_storage, extension):
    header = file_storage.stream.read(16)
    file_storage.stream.seek(0)
    if extension in {'jpg', 'jpeg'}:
        return header.startswith(b'\xff\xd8\xff')
    if extension == 'png':
        return header.startswith(b'\x89PNG\r\n\x1a\n')
    if extension == 'webp':
        return header.startswith(b'RIFF') and header[8:12] == b'WEBP'
    return False


def get_dashboard_data():
    conn = get_connection()
    try:
        total_schools = conn.execute('SELECT COUNT(*) FROM schools').fetchone()[0]
        total_assets = conn.execute('SELECT COUNT(*) FROM assets').fetchone()[0]
        total_asset_units = conn.execute('SELECT COALESCE(SUM(quantity), 0) FROM assets').fetchone()[0]
        damaged_assets = conn.execute(
            "SELECT COUNT(*) FROM assets WHERE condition IN ('Needs Repair', 'Damaged')"
        ).fetchone()[0]

        total_maintenance = conn.execute('SELECT COUNT(*) FROM maintenance').fetchone()[0]
        pending_maintenance = conn.execute(
            "SELECT COUNT(*) FROM maintenance WHERE status = 'Pending'"
        ).fetchone()[0]
        in_progress_maintenance = conn.execute(
            "SELECT COUNT(*) FROM maintenance WHERE status = 'In Progress'"
        ).fetchone()[0]
        completed_maintenance = conn.execute(
            "SELECT COUNT(*) FROM maintenance WHERE status = 'Completed'"
        ).fetchone()[0]

        total_complaints = conn.execute('SELECT COUNT(*) FROM public_reports').fetchone()[0]
        pending_complaints = conn.execute(
            "SELECT COUNT(*) FROM public_reports WHERE status = 'Pending Verification'"
        ).fetchone()[0]
        approved_complaints = conn.execute(
            "SELECT COUNT(*) FROM public_reports WHERE status = 'Approved'"
        ).fetchone()[0]
        rejected_complaints = conn.execute(
            "SELECT COUNT(*) FROM public_reports WHERE status = 'Rejected'"
        ).fetchone()[0]

        attention_issues = conn.execute("""
            SELECT id, school_name, district, asset_type, priority, status
            FROM maintenance
            WHERE status IN ('Pending', 'In Progress')
            ORDER BY CASE priority
                WHEN 'Critical' THEN 1
                WHEN 'High' THEN 2
                WHEN 'Medium' THEN 3
                ELSE 4
            END, id DESC
            LIMIT 8
        """).fetchall()

        recent_reports = conn.execute("""
            SELECT id, school_name, village, district, problem_type, status
            FROM public_reports
            ORDER BY id DESC
            LIMIT 8
        """).fetchall()

        return {
            'total_schools': total_schools,
            'total_assets': total_assets,
            'total_asset_units': total_asset_units,
            'damaged_assets': damaged_assets,
            'total_maintenance': total_maintenance,
            'pending_maintenance': pending_maintenance,
            'in_progress_maintenance': in_progress_maintenance,
            'completed_maintenance': completed_maintenance,
            'total_complaints': total_complaints,
            'pending_complaints': pending_complaints,
            'approved_complaints': approved_complaints,
            'rejected_complaints': rejected_complaints,
            'attention_issues': attention_issues,
            'recent_reports': recent_reports,
        }
    finally:
        conn.close()


@app.route('/sw.js')
def service_worker():
    return send_from_directory(os.path.join(BUNDLE_DIR, 'static'), 'sw.js', mimetype='application/javascript')


@app.route('/favicon.ico')
def favicon():
    return send_from_directory(os.path.join(BUNDLE_DIR, 'static', 'img'), 'favicon.png', mimetype='image/png')


@app.route('/static/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


@app.route('/')
def home():
    conn = get_connection()
    try:
        stats = {
            'schools': conn.execute('SELECT COUNT(*) FROM schools').fetchone()[0],
            'assets': conn.execute('SELECT COALESCE(SUM(quantity), 0) FROM assets').fetchone()[0],
            'resolved': conn.execute(
                "SELECT COUNT(*) FROM maintenance WHERE status = 'Completed'"
            ).fetchone()[0],
            'reports': conn.execute('SELECT COUNT(*) FROM public_reports').fetchone()[0],
        }
    finally:
        conn.close()
    return render_template('index.html', stats=stats)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'username' in session:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        selected_role = request.form.get('selected_role', '').strip()

        conn = get_connection()
        try:
            user = conn.execute(
                'SELECT * FROM users WHERE LOWER(username) = ?', (username,)
            ).fetchone()

            if not user or not user['is_active'] or not check_password_hash(user['password_hash'], password):
                return render_template(
                    'login.html',
                    error='Invalid credentials or inactive account.',
                    selected_role=selected_role,
                )

            if selected_role and selected_role in ROLES and user['role'] != selected_role:
                return render_template(
                    'login.html',
                    error=f"Account '@{user['username']}' is assigned to {user['role']}, not {selected_role}. Please pick the matching role portal.",
                    selected_role=selected_role,
                )

            csrf_token = session.get('csrf_token')
            session.clear()
            if csrf_token:
                session['csrf_token'] = csrf_token
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['full_name'] = user['full_name']
            session['role'] = user['role']
            session['district'] = user['district']

            log_audit(conn, 'LOGIN', 'user', user['id'], f"Signed in as {user['role']}")
            conn.commit()
        finally:
            conn.close()

        flash(f"Welcome back, {session['full_name']} ({session['role']}).", 'success')
        return redirect(url_for('dashboard'))

    return render_template('login.html')


@app.route('/logout', methods=['POST'])
@login_required
def logout():
    conn = get_connection()
    try:
        log_audit(conn, 'LOGOUT', 'user', session.get('user_id', ''), 'Signed out')
        conn.commit()
    finally:
        conn.close()
    session.clear()
    flash('You have been logged out securely.', 'info')
    return redirect(url_for('login'))


@app.route('/dashboard')
@login_required
def dashboard():
    data = get_dashboard_data()
    return render_template('dashboard.html', **data)


# -------------------- SCHOOLS CRUD --------------------
@app.route('/schools', methods=['GET', 'POST'])
@capability_required('schools_view')
def schools():
    if request.method == 'POST':
        if not has_cap('schools_add'):
            abort(403, description='Your role cannot add schools.')

        school_code = request.form.get('school_code', '').strip().upper()
        school_name = request.form.get('school_name', '').strip()
        district = request.form.get('district', '').strip()
        taluk = request.form.get('taluk', '').strip()
        village = request.form.get('village', '').strip()
        address = request.form.get('address', '').strip()
        headmaster_name = request.form.get('headmaster_name', '').strip()
        contact_phone = request.form.get('contact_phone', '').strip()

        if not school_code or not school_name or not district:
            flash('School Code, School Name, and District are required.', 'error')
            return redirect(url_for('schools'))

        now = utc_now()
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO schools (school_code, school_name, district, taluk, village, address, headmaster_name, contact_phone, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (school_code, school_name, district, taluk, village, address, headmaster_name, contact_phone, now, now),
            )
            new_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
            log_audit(conn, 'CREATE', 'school', new_id, f'{school_code} - {school_name} ({district})')
            conn.commit()
            flash(f'School "{school_name}" added successfully.', 'success')
        except sqlite3.IntegrityError:
            flash(f'School Code "{school_code}" already exists.', 'error')
        finally:
            conn.close()

        return redirect(url_for('schools'))

    q = request.args.get('q', '').strip()
    district_filter = request.args.get('district', '').strip()

    conn = get_connection()
    try:
        query = 'SELECT * FROM schools WHERE 1=1'
        params = []
        if q:
            query += ' AND (school_name LIKE ? OR school_code LIKE ? OR village LIKE ?)'
            like = f'%{q}%'
            params.extend([like, like, like])
        if district_filter:
            query += ' AND district = ?'
            params.append(district_filter)
        query += ' ORDER BY id DESC'

        records = conn.execute(query, params).fetchall()
        districts = [
            row['district']
            for row in conn.execute(
                "SELECT DISTINCT district FROM schools WHERE district != '' ORDER BY district"
            ).fetchall()
        ]
    finally:
        conn.close()

    return render_template(
        'schools.html',
        records=records,
        districts=districts,
        q=q,
        district_filter=district_filter,
    )


@app.route('/schools/<int:school_id>/edit', methods=['POST'])
@capability_required('schools_edit')
def edit_school(school_id):
    school_code = request.form.get('school_code', '').strip().upper()
    school_name = request.form.get('school_name', '').strip()
    district = request.form.get('district', '').strip()
    taluk = request.form.get('taluk', '').strip()
    village = request.form.get('village', '').strip()
    address = request.form.get('address', '').strip()
    headmaster_name = request.form.get('headmaster_name', '').strip()
    contact_phone = request.form.get('contact_phone', '').strip()

    if not school_code or not school_name or not district:
        flash('School Code, School Name, and District are required.', 'error')
        return redirect(url_for('schools'))

    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE schools
            SET school_code = ?, school_name = ?, district = ?, taluk = ?, village = ?,
                address = ?, headmaster_name = ?, contact_phone = ?, updated_at = ?
            WHERE id = ?
            """,
            (school_code, school_name, district, taluk, village, address, headmaster_name, contact_phone, utc_now(), school_id),
        )
        log_audit(conn, 'UPDATE', 'school', school_id, f'{school_code} - {school_name}')
        conn.commit()
        flash('School updated successfully.', 'success')
    except sqlite3.IntegrityError:
        flash(f'School Code "{school_code}" belongs to another school.', 'error')
    finally:
        conn.close()

    return redirect(url_for('schools'))


@app.route('/schools/<int:school_id>/delete', methods=['POST'])
@capability_required('schools_delete')
def delete_school(school_id):
    conn = get_connection()
    try:
        row = conn.execute('SELECT school_name FROM schools WHERE id = ?', (school_id,)).fetchone()
        if not row:
            flash('School not found.', 'error')
            return redirect(url_for('schools'))
        conn.execute('DELETE FROM schools WHERE id = ?', (school_id,))
        log_audit(conn, 'DELETE', 'school', school_id, row['school_name'])
        conn.commit()
        flash(f"Deleted school \"{row['school_name']}\".", 'success')
    finally:
        conn.close()
    return redirect(url_for('schools'))


# -------------------- ASSETS CRUD --------------------
@app.route('/assets', methods=['GET', 'POST'])
@capability_required('assets_view')
def assets():
    if request.method == 'POST':
        if not has_cap('assets_add'):
            abort(403, description='Your role has view-only access to assets.')

        school_name = request.form.get('school_name', '').strip()
        district = request.form.get('district', '').strip()
        asset_type = request.form.get('asset_type', '').strip()
        condition = request.form.get('condition', '').strip()
        notes = request.form.get('notes', '').strip()

        try:
            quantity = int(request.form.get('quantity', '0'))
        except ValueError:
            quantity = 0

        if not school_name or not district or asset_type not in ASSET_TYPES or condition not in ASSET_CONDITIONS or quantity < 1:
            flash('Please provide valid school, district, asset type, quantity (>=1), and condition.', 'error')
            return redirect(url_for('assets'))

        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO assets (school_name, district, asset_type, quantity, condition, notes, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (school_name, district, asset_type, quantity, condition, notes, utc_now()),
            )
            new_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
            log_audit(conn, 'CREATE', 'asset', new_id, f'{school_name} | {asset_type} x{quantity} ({condition})')
            conn.commit()
            flash('Asset record added successfully.', 'success')
        finally:
            conn.close()

        return redirect(url_for('assets'))

    q = request.args.get('q', '').strip()
    condition_filter = request.args.get('condition', '').strip()

    conn = get_connection()
    try:
        query = 'SELECT * FROM assets WHERE 1=1'
        params = []
        if q:
            query += ' AND (school_name LIKE ? OR district LIKE ? OR asset_type LIKE ?)'
            like = f'%{q}%'
            params.extend([like, like, like])
        if condition_filter:
            query += ' AND condition = ?'
            params.append(condition_filter)
        query += ' ORDER BY id DESC'

        records = conn.execute(query, params).fetchall()
        school_names = [
            row['school_name']
            for row in conn.execute('SELECT DISTINCT school_name FROM schools ORDER BY school_name').fetchall()
        ]
    finally:
        conn.close()

    return render_template(
        'assets.html',
        records=records,
        school_names=school_names,
        q=q,
        condition_filter=condition_filter,
    )


@app.route('/assets/<int:asset_id>/edit', methods=['POST'])
@capability_required('assets_edit')
def edit_asset(asset_id):
    school_name = request.form.get('school_name', '').strip()
    district = request.form.get('district', '').strip()
    asset_type = request.form.get('asset_type', '').strip()
    condition = request.form.get('condition', '').strip()
    notes = request.form.get('notes', '').strip()

    try:
        quantity = int(request.form.get('quantity', '0'))
    except ValueError:
        quantity = 0

    if not school_name or not district or asset_type not in ASSET_TYPES or condition not in ASSET_CONDITIONS or quantity < 1:
        flash('Invalid asset update details.', 'error')
        return redirect(url_for('assets'))

    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE assets
            SET school_name = ?, district = ?, asset_type = ?, quantity = ?, condition = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (school_name, district, asset_type, quantity, condition, notes, utc_now(), asset_id),
        )
        log_audit(conn, 'UPDATE', 'asset', asset_id, f'{school_name} | {asset_type} x{quantity} ({condition})')
        conn.commit()
        flash('Asset updated successfully.', 'success')
    finally:
        conn.close()

    return redirect(url_for('assets'))


@app.route('/assets/<int:asset_id>/delete', methods=['POST'])
@capability_required('assets_delete')
def delete_asset(asset_id):
    conn = get_connection()
    try:
        row = conn.execute('SELECT school_name, asset_type FROM assets WHERE id = ?', (asset_id,)).fetchone()
        if not row:
            flash('Asset record not found.', 'error')
            return redirect(url_for('assets'))
        conn.execute('DELETE FROM assets WHERE id = ?', (asset_id,))
        log_audit(conn, 'DELETE', 'asset', asset_id, f"{row['school_name']} - {row['asset_type']}")
        conn.commit()
        flash('Asset record deleted.', 'success')
    finally:
        conn.close()
    return redirect(url_for('assets'))


# -------------------- MAINTENANCE CRUD & WORKFLOW --------------------
@app.route('/maintenance', methods=['GET', 'POST'])
@capability_required('maintenance_view')
def maintenance():
    if request.method == 'POST':
        if not has_cap('maintenance_add'):
            abort(403, description='Maintenance Staff cannot create new requests here.')

        school_name = request.form.get('school_name', '').strip()
        district = request.form.get('district', '').strip()
        asset_type = request.form.get('asset_type', '').strip()
        priority = request.form.get('priority', 'Medium').strip()
        description = request.form.get('description', '').strip()

        if priority not in MAINTENANCE_PRIORITIES:
            priority = 'Medium'

        if not school_name or not district or asset_type not in ASSET_TYPES or not description:
            flash('Please fill in all required maintenance fields.', 'error')
            return redirect(url_for('maintenance'))

        now = utc_now()
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO maintenance
                (school_name, district, asset_type, description, status, priority, reported_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'Pending', ?, ?, ?, ?)
                """,
                (school_name, district, asset_type, description, priority, session['username'], now, now),
            )
            new_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
            log_audit(conn, 'CREATE', 'maintenance', new_id, f'{school_name} | {asset_type} ({priority})')
            conn.commit()
            flash('Maintenance issue reported successfully.', 'success')
        finally:
            conn.close()

        return redirect(url_for('maintenance'))

    q = request.args.get('q', '').strip()
    status_filter = request.args.get('status', '').strip()

    conn = get_connection()
    try:
        query = 'SELECT * FROM maintenance WHERE 1=1'
        params = []
        if q:
            query += ' AND (school_name LIKE ? OR district LIKE ? OR asset_type LIKE ? OR description LIKE ?)'
            like = f'%{q}%'
            params.extend([like, like, like, like])
        if status_filter:
            query += ' AND status = ?'
            params.append(status_filter)
        query += ' ORDER BY id DESC'

        records = conn.execute(query, params).fetchall()
        school_names = [
            row['school_name']
            for row in conn.execute('SELECT DISTINCT school_name FROM schools ORDER BY school_name').fetchall()
        ]
    finally:
        conn.close()

    return render_template(
        'maintenance.html',
        records=records,
        school_names=school_names,
        q=q,
        status_filter=status_filter,
    )


@app.route('/maintenance/<int:issue_id>/status', methods=['POST'])
@capability_required('maintenance_update_status')
def update_maintenance_status(issue_id):
    new_status = request.form.get('status', '').strip()
    resolution_notes = request.form.get('resolution_notes', '').strip()

    if new_status not in MAINTENANCE_STATUSES:
        flash('Invalid maintenance status.', 'error')
        return redirect(url_for('maintenance'))

    conn = get_connection()
    try:
        row = conn.execute('SELECT id FROM maintenance WHERE id = ?', (issue_id,)).fetchone()
        if not row:
            flash('Maintenance issue not found.', 'error')
            return redirect(url_for('maintenance'))

        conn.execute(
            """
            UPDATE maintenance
            SET status = ?, resolution_notes = ?, updated_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, resolution_notes, session['username'], utc_now(), issue_id),
        )
        log_audit(conn, 'STATUS_UPDATE', 'maintenance', issue_id, f'Status -> {new_status}')
        conn.commit()
        flash(f'Maintenance issue #{issue_id} marked as {new_status}.', 'success')
    finally:
        conn.close()

    return redirect(url_for('maintenance'))


@app.route('/maintenance/<int:issue_id>/edit', methods=['POST'])
@capability_required('maintenance_edit')
def edit_maintenance(issue_id):
    school_name = request.form.get('school_name', '').strip()
    district = request.form.get('district', '').strip()
    asset_type = request.form.get('asset_type', '').strip()
    priority = request.form.get('priority', 'Medium').strip()
    description = request.form.get('description', '').strip()

    if not school_name or not district or asset_type not in ASSET_TYPES or priority not in MAINTENANCE_PRIORITIES or not description:
        flash('Invalid maintenance edit details.', 'error')
        return redirect(url_for('maintenance'))

    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE maintenance
            SET school_name = ?, district = ?, asset_type = ?, priority = ?, description = ?, updated_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (school_name, district, asset_type, priority, description, session['username'], utc_now(), issue_id),
        )
        log_audit(conn, 'UPDATE', 'maintenance', issue_id, f'{school_name} | {asset_type} ({priority})')
        conn.commit()
        flash(f'Maintenance issue #{issue_id} updated.', 'success')
    finally:
        conn.close()

    return redirect(url_for('maintenance'))


@app.route('/maintenance/<int:issue_id>/delete', methods=['POST'])
@capability_required('maintenance_delete')
def delete_maintenance(issue_id):
    conn = get_connection()
    try:
        row = conn.execute('SELECT school_name, asset_type FROM maintenance WHERE id = ?', (issue_id,)).fetchone()
        if not row:
            flash('Maintenance issue not found.', 'error')
            return redirect(url_for('maintenance'))
        conn.execute('DELETE FROM maintenance WHERE id = ?', (issue_id,))
        log_audit(conn, 'DELETE', 'maintenance', issue_id, f"{row['school_name']} - {row['asset_type']}")
        conn.commit()
        flash(f'Deleted maintenance issue #{issue_id}.', 'success')
    finally:
        conn.close()

    return redirect(url_for('maintenance'))


# -------------------- PUBLIC REPORT (NO LOGIN REQUIRED) --------------------
@app.route('/public-report', methods=['GET', 'POST'])
def public_report():
    if request.method == 'POST':
        school_name = request.form.get('school_name', '').strip()
        village = request.form.get('village', '').strip()
        district = request.form.get('district', '').strip()
        problem_type = request.form.get('problem_type', '').strip()
        description = request.form.get('description', '').strip()

        if not school_name or not village or not district or problem_type not in ASSET_TYPES or not description:
            flash('Please fill in all required fields.', 'error')
            return redirect(url_for('public_report'))

        photo = request.files.get('photo')
        if not photo or photo.filename == '':
            flash('Please attach a photo of the issue.', 'error')
            return redirect(url_for('public_report'))

        filename = secure_filename(photo.filename)
        if '.' not in filename:
            flash('Invalid photo filename.', 'error')
            return redirect(url_for('public_report'))

        extension = filename.rsplit('.', 1)[-1].lower()
        if extension not in ALLOWED_EXTENSIONS:
            flash('Only PNG, JPG, JPEG, and WEBP images are allowed.', 'error')
            return redirect(url_for('public_report'))

        if not is_valid_image_stream(photo, extension):
            flash('Uploaded file content does not match a valid PNG/JPG/WEBP image.', 'error')
            return redirect(url_for('public_report'))

        unique_name = f'{uuid.uuid4()}.{extension}'
        photo.save(os.path.join(app.config['UPLOAD_FOLDER'], unique_name))

        now = utc_now()
        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO public_reports
                (school_name, village, district, problem_type, photo, description, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'Pending Verification', ?, ?)
                """,
                (school_name, village, district, problem_type, unique_name, description, now, now),
            )
            new_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
            log_audit(conn, 'PUBLIC_REPORT', 'public_report', new_id, f'{school_name}, {village} ({problem_type})')
            conn.commit()
            flash('Thank you! Your school complaint has been submitted for verification.', 'success')
        finally:
            conn.close()

        return redirect(url_for('public_report'))

    status_filter = request.args.get('status', '').strip()
    conn = get_connection()
    try:
        query = 'SELECT * FROM public_reports WHERE 1=1'
        params = []
        if status_filter:
            query += ' AND status = ?'
            params.append(status_filter)
        query += ' ORDER BY id DESC'
        records = conn.execute(query, params).fetchall()
    finally:
        conn.close()

    return render_template('public_report.html', records=records, status_filter=status_filter)


# -------------------- COMPLAINT VERIFICATION --------------------
@app.route('/verification')
@capability_required('verification_view')
def verification():
    status_filter = request.args.get('status', '').strip()
    conn = get_connection()
    try:
        query = 'SELECT * FROM public_reports WHERE 1=1'
        params = []
        if status_filter:
            query += ' AND status = ?'
            params.append(status_filter)
        query += ' ORDER BY id DESC'
        records = conn.execute(query, params).fetchall()
    finally:
        conn.close()

    return render_template('verification.html', records=records, status_filter=status_filter)


@app.route('/verify/<int:report_id>', methods=['POST'])
@capability_required('verification_decide')
def verify_report(report_id):
    action = request.form.get('action', '').strip()
    notes = request.form.get('verification_notes', '').strip()
    create_maintenance = request.form.get('create_maintenance') == '1'

    if action not in {'Approved', 'Rejected'}:
        flash('Invalid verification action.', 'error')
        return redirect(url_for('verification'))

    now = utc_now()
    conn = get_connection()
    try:
        report = conn.execute('SELECT * FROM public_reports WHERE id = ?', (report_id,)).fetchone()
        if not report:
            flash('Complaint not found.', 'error')
            return redirect(url_for('verification'))

        conn.execute(
            """
            UPDATE public_reports
            SET status = ?, verified_by = ?, verification_notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (action, session['username'], notes, now, report_id),
        )

        if action == 'Approved' and create_maintenance:
            conn.execute(
                """
                INSERT INTO maintenance
                (school_name, district, asset_type, description, status, priority, reported_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'Pending', 'High', ?, ?, ?)
                """,
                (
                    report['school_name'],
                    report['district'],
                    report['problem_type'] if report['problem_type'] in ASSET_TYPES else 'Other',
                    f"[From Public Report #{report_id}] {report['description']}",
                    session['username'],
                    now,
                    now,
                ),
            )

        log_audit(
            conn,
            f'VERIFY_{action.upper()}',
            'public_report',
            report_id,
            f"{report['school_name']}" + (' + Maintenance ticket created' if action == 'Approved' and create_maintenance else ''),
        )
        conn.commit()
        flash(f'Complaint #{report_id} marked as {action}.', 'success')
    finally:
        conn.close()

    return redirect(url_for('verification'))


@app.route('/verify/<int:report_id>/delete', methods=['POST'])
@capability_required('verification_delete')
def delete_report(report_id):
    conn = get_connection()
    try:
        report = conn.execute('SELECT school_name, photo FROM public_reports WHERE id = ?', (report_id,)).fetchone()
        if not report:
            flash('Report not found.', 'error')
            return redirect(url_for('verification'))
        conn.execute('DELETE FROM public_reports WHERE id = ?', (report_id,))
        log_audit(conn, 'DELETE', 'public_report', report_id, report['school_name'])
        conn.commit()
        if report['photo']:
            photo_path = os.path.join(app.config['UPLOAD_FOLDER'], os.path.basename(report['photo']))
            if os.path.exists(photo_path):
                try:
                    os.remove(photo_path)
                except OSError:
                    pass
        flash(f'Public report #{report_id} deleted.', 'success')
    finally:
        conn.close()
    return redirect(url_for('verification'))


# -------------------- USER & ROLE MANAGEMENT (STATE ADMIN) --------------------
@app.route('/users', methods=['GET', 'POST'])
@capability_required('users_manage')
def users():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        full_name = request.form.get('full_name', '').strip()
        role = request.form.get('role', '').strip()
        district = request.form.get('district', 'All Districts').strip() or 'All Districts'
        password = request.form.get('password', '')

        if not username or not full_name or role not in ROLES or len(password) < 6:
            flash('Provide username, full name, valid role, and password (min 6 chars).', 'error')
            return redirect(url_for('users'))

        conn = get_connection()
        try:
            conn.execute(
                """
                INSERT INTO users (username, full_name, password_hash, role, district, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (username, full_name, generate_password_hash(password), role, district, utc_now()),
            )
            new_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
            log_audit(conn, 'CREATE_USER', 'user', new_id, f'{username} ({role})')
            conn.commit()
            flash(f'User "{username}" ({role}) created.', 'success')
        except sqlite3.IntegrityError:
            flash(f'Username "{username}" already exists.', 'error')
        finally:
            conn.close()

        return redirect(url_for('users'))

    conn = get_connection()
    try:
        user_rows = conn.execute(
            'SELECT id, username, full_name, role, district, is_active, created_at FROM users ORDER BY id ASC'
        ).fetchall()
    finally:
        conn.close()

    return render_template('users.html', users=user_rows, role_capabilities=ROLE_CAPABILITIES)


@app.route('/users/<int:user_id>/update', methods=['POST'])
@capability_required('users_manage')
def update_user(user_id):
    role = request.form.get('role', '').strip()
    district = request.form.get('district', 'All Districts').strip() or 'All Districts'
    is_active = 1 if request.form.get('is_active') == '1' else 0
    new_password = request.form.get('new_password', '')

    if role not in ROLES:
        flash('Invalid role selected.', 'error')
        return redirect(url_for('users'))

    if user_id == session.get('user_id') and not is_active:
        flash('You cannot deactivate your own active admin session.', 'error')
        return redirect(url_for('users'))

    conn = get_connection()
    try:
        if new_password:
            if len(new_password) < 6:
                flash('New password must be at least 6 characters.', 'error')
                return redirect(url_for('users'))
            conn.execute(
                'UPDATE users SET role = ?, district = ?, is_active = ?, password_hash = ? WHERE id = ?',
                (role, district, is_active, generate_password_hash(new_password), user_id),
            )
        else:
            conn.execute(
                'UPDATE users SET role = ?, district = ?, is_active = ? WHERE id = ?',
                (role, district, is_active, user_id),
            )
        log_audit(conn, 'UPDATE_USER', 'user', user_id, f'role={role}, active={is_active}')
        conn.commit()
        flash('User role & status updated.', 'success')
    finally:
        conn.close()

    return redirect(url_for('users'))


# -------------------- AUDIT LOGS --------------------
@app.route('/audit')
@capability_required('audit_view')
def audit():
    conn = get_connection()
    try:
        logs = conn.execute('SELECT * FROM audit_logs ORDER BY id DESC LIMIT 100').fetchall()
    finally:
        conn.close()
    return render_template('audit.html', logs=logs)


# -------------------- ERROR HANDLERS --------------------
@app.errorhandler(400)
def bad_request(error):
    return render_template('error.html', code=400, title='Bad Request', message=error.description), 400


@app.errorhandler(403)
def forbidden(error):
    return render_template('error.html', code=403, title='Access Denied', message=error.description), 403


@app.errorhandler(404)
def not_found(error):
    return render_template('error.html', code=404, title='Page Not Found', message='The requested page does not exist.'), 404


@app.errorhandler(413)
def file_too_large(error):
    flash('Uploaded file exceeds the 5 MB limit.', 'error')
    return redirect(request.referrer or url_for('public_report'))


def _open_browser_when_ready(url):
    for _ in range(40):
        try:
            urllib.request.urlopen(url, timeout=1)
            break
        except Exception:
            time.sleep(0.15)
    webbrowser.open(url)


if __name__ == '__main__':
    create_database()
    debug_mode = os.environ.get('FLASK_DEBUG', '0') == '1'
    host = os.environ.get('HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', 5000))
    open_host = '127.0.0.1' if host == '0.0.0.0' else host
    url = f'http://{open_host}:{port}'
    print('=' * 56)
    print('  Government School Asset Monitoring System')
    print(f'  Open URL: {url}')
    print('=' * 56)
    auto_open = os.environ.get('AUTO_OPEN_BROWSER', '1') != '0'
    if auto_open and (not debug_mode or os.environ.get('WERKZEUG_RUN_MAIN') == 'true'):
        threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()
    app.run(host=host, port=port, debug=debug_mode)
