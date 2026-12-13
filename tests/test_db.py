import os
from datetime import date

import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy.exc import IntegrityError

from smartmess import create_app
from smartmess.db import db
from smartmess.models import Attendance, Institution, Student, User

# Use an EMPTY throwaway database: the tests drop every table afterwards.
URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def colleges():
    app = create_app(database_url=URL, config={"SECRET_KEY": "test"})
    with app.app_context():
        upgrade()
        a, b = (Institution(name=n, official_name=n, normalized_name=n, affiliation_id=n, capacity=100)
                for n in ("a", "b"))
        db.session.add_all([a, b])
        db.session.commit()
        yield a.id, b.id
        db.session.remove()
        downgrade(revision="base")


def rejected(row):
    db.session.add(row)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_duplicate_college(colleges):
    rejected(Institution(name="A", official_name="A", normalized_name="a", affiliation_id="z", capacity=1))


def test_one_owner_per_college(colleges):
    def owner(n):
        return User(institution_id=colleges[0], full_name=n, email=n, username=n, password_hash="x", role="owner")
    db.session.add(owner("one"))
    db.session.commit()
    rejected(owner("two"))


def test_attendance_rules(colleges):
    a, b = colleges
    student = Student(institution_id=a, name="s", roll_no="1")
    db.session.add(student)
    db.session.commit()
    sid = student.id

    def scan(college):
        return Attendance(institution_id=college, student_id=sid, meal_date=date(2026, 12, 11),
                          meal_type="lunch", choice="veg", source="qr")
    rejected(scan(b))  # another college cannot use this student
    db.session.add(scan(a))
    db.session.commit()
    rejected(scan(a))  # counted only once
