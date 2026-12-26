# LearnHub

A full-stack Learning Management System (LMS) and MCQ quiz web app built with **Python (Flask)**, **SQLite**, **HTML/Jinja2**, and **CSS**.

## Features
- User registration, login, and logout with hashed passwords (`werkzeug.security`)
- Role-based access (`teacher` can create courses, lessons, and quiz questions; `student` can view notes and take quizzes)
- Course creation and lesson notes per course
- MCQ quizzes with server-side grading and attempt history

## Project Structure
```text
LearnHub/
├── app.py
├── learnhub.db
├── README.md
├── static/
│   └── style.css
└── templates/
    ├── auth.html
    ├── index.html
    ├── course.html
    └── quiz.html