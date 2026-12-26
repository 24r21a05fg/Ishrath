import json
import os
import sqlite3
from functools import wraps
from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "learnhub-dev-secret")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "learnhub_v2.db")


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
    db = sqlite3.connect(DB_PATH)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            role TEXT NOT NULL CHECK(role IN ('teacher', 'student'))
        );

        CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            teacher_id INTEGER NOT NULL,
            FOREIGN KEY (teacher_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS lessons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            notes TEXT NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses (id)
        );

        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            prompt TEXT NOT NULL,
            options_json TEXT NOT NULL,
            correct_index INTEGER NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses (id)
        );

        CREATE TABLE IF NOT EXISTS attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            course_id INTEGER NOT NULL,
            student_id INTEGER NOT NULL,
            student_name TEXT NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            FOREIGN KEY (course_id) REFERENCES courses (id),
            FOREIGN KEY (student_id) REFERENCES users (id)
        );
        """
    )
    db.commit()
    db.close()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def teacher_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        if session.get("role") != "teacher":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


@app.route("/")
@login_required
def index():
    db = get_db()
    courses = db.execute(
        """
        SELECT c.id, c.title, c.description, u.name AS teacher_name
        FROM courses c
        LEFT JOIN users u ON c.teacher_id = u.id
        ORDER BY c.id DESC
        """
    ).fetchall()
    return render_template(
        "index.html",
        courses=courses,
        user_name=session.get("name"),
        user_role=session.get("role"),
    )


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()

        if not name or not email:
            flash("Enter your first name and email.")
            return render_template("auth.html", mode="register")

        db = get_db()
        if db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone():
            flash("Email already registered. Please login.")
            return render_template("auth.html", mode="register")

        count = db.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        role = "teacher" if count == 0 else "student"

        cur = db.execute(
            "INSERT INTO users (name, email, role) VALUES (?, ?, ?)",
            (name, email, role),
        )
        db.commit()

        session.clear()
        session["user_id"] = cur.lastrowid
        session["name"] = name
        session["role"] = role
        return redirect(url_for("index"))

    return render_template("auth.html", mode="register")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None:
            flash("No account found with that email.")
            return render_template("auth.html", mode="login")

        session.clear()
        session["user_id"] = user["id"]
        session["name"] = user["name"]
        session["role"] = user["role"]
        return redirect(url_for("index"))

    return render_template("auth.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/add-course", methods=["POST"])
@teacher_required
def add_course():
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    if title and description:
        db = get_db()
        db.execute(
            "INSERT INTO courses (title, description, teacher_id) VALUES (?, ?, ?)",
            (title, description, session["user_id"]),
        )
        db.commit()
    return redirect(url_for("index"))


@app.route("/course/<int:course_id>", methods=["GET", "POST"])
@login_required
def course_detail(course_id):
    db = get_db()
    course = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        abort(404)

    if request.method == "POST":
        if session.get("role") != "teacher":
            abort(403)
        title = request.form.get("title", "").strip()
        notes = request.form.get("notes", "").strip()
        if title and notes:
            db.execute(
                "INSERT INTO lessons (course_id, title, notes) VALUES (?, ?, ?)",
                (course_id, title, notes),
            )
            db.commit()
        return redirect(url_for("course_detail", course_id=course_id))

    lessons = db.execute(
        "SELECT id, title, notes FROM lessons WHERE course_id = ? ORDER BY id ASC",
        (course_id,),
    ).fetchall()
    return render_template(
        "course.html",
        course=course,
        lessons=lessons,
        user_name=session.get("name"),
        user_role=session.get("role"),
    )


@app.route("/quiz/<int:course_id>", methods=["GET", "POST"])
@login_required
def quiz(course_id):
    db = get_db()
    course = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        abort(404)

    rows = db.execute(
        "SELECT id, prompt, options_json, correct_index FROM questions WHERE course_id = ? ORDER BY id ASC",
        (course_id,),
    ).fetchall()
    questions = [
        {
            "id": r["id"],
            "prompt": r["prompt"],
            "options": json.loads(r["options_json"]),
            "correct_index": r["correct_index"],
        }
        for r in rows
    ]

    result = None

    if request.method == "POST":
        action = request.form.get("action", "submit_quiz")

        if action == "add_question":
            if session.get("role") != "teacher":
                abort(403)
            prompt = request.form.get("question", "").strip()
            options = [
                o.strip()
                for o in request.form.get("options", "").split(",")
                if o.strip()
            ]
            try:
                correct_index = int(request.form.get("correct_index", "0"))
            except ValueError:
                correct_index = 0

            if prompt and len(options) >= 2 and 0 <= correct_index < len(options):
                db.execute(
                    "INSERT INTO questions (course_id, prompt, options_json, correct_index) VALUES (?, ?, ?, ?)",
                    (course_id, prompt, json.dumps(options), correct_index),
                )
                db.commit()
            return redirect(url_for("quiz", course_id=course_id))

        if session.get("role") != "student":
            return "Only students can submit quizzes.", 403

        student_id = session["user_id"]
        student_row = db.execute(
            "SELECT name FROM users WHERE id = ?", (student_id,)
        ).fetchone()
        student_name = (
            student_row["name"] if student_row else session.get("name", "Student")
        )

        score = 0
        total = len(questions)
        for q in questions:
            ans = request.form.get(f"q_{q['id']}")
            if ans is not None and ans.isdigit() and int(ans) == q["correct_index"]:
                score += 1

        db.execute(
            "INSERT INTO attempts (course_id, student_id, student_name, score, total) VALUES (?, ?, ?, ?, ?)",
            (course_id, student_id, student_name, score, total),
        )
        db.commit()
        result = {"student_name": student_name, "score": score, "total": total}

    attempts = db.execute(
        "SELECT student_name, score, total FROM attempts WHERE course_id = ? ORDER BY id DESC",
        (course_id,),
    ).fetchall()

    return render_template(
        "quiz.html",
        course=course,
        questions=questions,
        result=result,
        attempts=attempts,
        user_name=session.get("name"),
        user_role=session.get("role"),
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True)