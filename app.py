import os
import sqlite3
from flask import Flask, render_template, request, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "learnhub-dev-secret-key")

DB_PATH = os.environ.get("DB_PATH", "learnhub.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            teacher_id INTEGER NOT NULL,
            FOREIGN KEY (teacher_id) REFERENCES users (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            prompt TEXT NOT NULL,
            option_a TEXT NOT NULL,
            option_b TEXT NOT NULL,
            option_c TEXT NOT NULL,
            option_d TEXT NOT NULL,
            correct_option TEXT NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses (id),
            FOREIGN KEY (student_id) REFERENCES users (id)
        )
    """)

    conn.commit()
    conn.close()


init_db()


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return user


@app.route("/")
def index():
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    conn = get_db()
    courses = conn.execute("""
        SELECT c.*, u.name AS teacher_name
        FROM courses c
        JOIN users u ON c.teacher_id = u.id
        ORDER BY c.id DESC
    """).fetchall()

    results = conn.execute("""
        SELECT r.*, u.name AS student_name, c.title AS course_title
        FROM results r
        JOIN users u ON r.student_id = u.id
        JOIN courses c ON r.course_id = c.id
        ORDER BY r.id DESC
    """).fetchall()
    conn.close()

    return render_template("index.html", user=user, courses=courses, results=results)


@app.route("/register", methods=["GET", "POST"])
def register():
    error = None
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "student").strip().lower()
        if role not in ("student", "teacher"):
            role = "student"

        if not name or not email or not password:
            error = "All fields are required."
        else:
            conn = get_db()
            existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if existing:
                conn.close()
                error = "Email already registered. Please log in."
            else:
                pw_hash = generate_password_hash(password)
                cur = conn.cursor()
                cur.execute(
                    "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                    (name, email, pw_hash, role),
                )
                conn.commit()
                user_id = cur.lastrowid
                conn.close()

                session.clear()
                session["user_id"] = user_id
                return redirect(url_for("index"))

    return render_template("auth.html", mode="register", error=error)


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            return redirect(url_for("index"))

        error = "Invalid email or password."

    return render_template("auth.html", mode="login", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/courses/create", methods=["POST"])
def create_course():
    user = current_user()
    if not user or user["role"] != "teacher":
        return redirect(url_for("index"))

    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    if title and description:
        conn = get_db()
        conn.execute(
            "INSERT INTO courses (title, description, teacher_id) VALUES (?, ?, ?)",
            (title, description, user["id"]),
        )
        conn.commit()
        conn.close()

    return redirect(url_for("index"))


@app.route("/courses/<int:course_id>/questions", methods=["POST"])
def add_question(course_id):
    user = current_user()
    if not user or user["role"] != "teacher":
        return redirect(url_for("index"))

    prompt = request.form.get("prompt", "").strip()
    option_a = request.form.get("option_a", "").strip()
    option_b = request.form.get("option_b", "").strip()
    option_c = request.form.get("option_c", "").strip()
    option_d = request.form.get("option_d", "").strip()
    correct_option = request.form.get("correct_option", "A").strip().upper()
    if correct_option not in ("A", "B", "C", "D"):
        correct_option = "A"

    if prompt and option_a and option_b and option_c and option_d:
        conn = get_db()
        conn.execute(
            """
            INSERT INTO questions (course_id, prompt, option_a, option_b, option_c, option_d, correct_option)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (course_id, prompt, option_a, option_b, option_c, option_d, correct_option),
        )
        conn.commit()
        conn.close()

    return redirect(url_for("quiz", course_id=course_id))


@app.route("/courses/<int:course_id>/quiz", methods=["GET", "POST"])
def quiz(course_id):
    user = current_user()
    if not user:
        return redirect(url_for("login"))

    conn = get_db()
    course = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if not course:
        conn.close()
        return redirect(url_for("index"))

    questions = conn.execute(
        "SELECT * FROM questions WHERE course_id = ? ORDER BY id ASC",
        (course_id,),
    ).fetchall()

    score = None
    total = len(questions)

    if request.method == "POST" and user["role"] == "student" and total > 0:
        score = 0
        for q in questions:
            picked = request.form.get(f"q_{q['id']}", "").strip().upper()
            if picked == q["correct_option"]:
                score += 1

        conn.execute(
            "INSERT INTO results (course_id, student_id, score, total) VALUES (?, ?, ?, ?)",
            (course_id, user["id"], score, total),
        )
        conn.commit()

    conn.close()
    return render_template(
        "quiz.html",
        user=user,
        course=course,
        questions=questions,
        score=score,
        total=total,
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)