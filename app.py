import json
import os
import sqlite3
from flask import Flask, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-change-me")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "learnhub.db"))


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student'
        );

        CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            teacher_id INTEGER NOT NULL,
            FOREIGN KEY (teacher_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            prompt TEXT NOT NULL,
            options_json TEXT NOT NULL,
            answer TEXT NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses (id)
        );

        CREATE TABLE IF NOT EXISTS quiz_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses (id),
            FOREIGN KEY (student_id) REFERENCES users (id)
        );
        """
    )
    conn.commit()
    conn.close()


# Run on import so Gunicorn creates tables on Render too
init_db()


def current_user():
    if "user_id" not in session:
        return None
    return {
        "id": session["user_id"],
        "name": session.get("user_name", ""),
        "role": session.get("user_role", "student"),
    }


@app.route("/")
def index():
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    db = get_db()
    courses = db.execute(
        """
        SELECT c.id, c.title, c.description, u.name AS teacher_name
        FROM courses c
        JOIN users u ON u.id = c.teacher_id
        ORDER BY c.id DESC
        """
    ).fetchall()

    results = db.execute(
        """
        SELECT r.score, r.total, c.title AS course_title, s.name AS student_name
        FROM quiz_results r
        JOIN courses c ON c.id = r.course_id
        JOIN users s ON s.id = r.student_id
        ORDER BY r.id DESC
        """
    ).fetchall()

    return render_template("index.html", user=user, courses=courses, results=results)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "student").strip().lower()
        if role not in ("student", "teacher"):
            role = "student"

        if not name or not email or not password:
            return render_template("auth.html", mode="register", error="All fields are required.")

        db = get_db()
        if db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            return render_template("auth.html", mode="register", error="Email already registered.")

        cur = db.execute(
            "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
            (name, email, generate_password_hash(password), role),
        )
        db.commit()
        session["user_id"] = cur.lastrowid
        session["user_name"] = name
        session["user_role"] = role
        return redirect(url_for("index"))

    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["user_role"] = user["role"]
            return redirect(url_for("index"))

        return render_template("auth.html", mode="login", error="Invalid email or password.")

    return render_template("auth.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/courses/create", methods=["POST"])
def create_course():
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    if title:
        db = get_db()
        db.execute(
            "INSERT INTO courses (title, description, teacher_id) VALUES (?, ?, ?)",
            (title, description, user["id"]),
        )
        db.commit()
    return redirect(url_for("index"))


@app.route("/courses/<int:course_id>/questions", methods=["POST"])
def add_question(course_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    prompt = request.form.get("prompt", "").strip()
    raw_options = request.form.get("options", "")
    options = [opt.strip() for opt in raw_options.splitlines() if opt.strip()]
    answer = request.form.get("answer", "").strip()

    if prompt and options and answer:
        db = get_db()
        db.execute(
            "INSERT INTO questions (course_id, prompt, options_json, answer) VALUES (?, ?, ?, ?)",
            (course_id, prompt, json.dumps(options), answer),
        )
        db.commit()
    return redirect(url_for("quiz", course_id=course_id))


@app.route("/quiz/<int:course_id>", methods=["GET", "POST"])
def quiz(course_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    db = get_db()
    course = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if not course:
        return redirect(url_for("index"))

    rows = db.execute("SELECT * FROM questions WHERE course_id = ? ORDER BY id", (course_id,)).fetchall()
    questions = [
        {
            "id": r["id"],
            "prompt": r["prompt"],
            "options": json.loads(r["options_json"]),
            "answer": r["answer"],
        }
        for r in rows
    ]

    score = None
    total = len(questions)

    if request.method == "POST" and total > 0:
        score = 0
        for q in questions:
            chosen = request.form.get(f"q_{q['id']}", "").strip()
            if chosen == q["answer"]:
                score += 1

        # Always record under the logged-in student's id
        db.execute(
            "INSERT INTO quiz_results (course_id, student_id, score, total) VALUES (?, ?, ?, ?)",
            (course_id, user["id"], score, total),
        )
        db.commit()

    return render_template("quiz.html", user=user, course=course, questions=questions, score=score, total=total)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)