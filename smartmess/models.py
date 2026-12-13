import hashlib

from flask_login import UserMixin

from .db import db

C, S, I, F = db.Column, db.String, db.Integer, db.Float


def pk():
    return C(I, primary_key=True)


def tenant():
    return C(I, db.ForeignKey("institutions.id"), nullable=False, index=True)


def req(kind, **kw):
    return C(kind, nullable=False, **kw)


def now():
    return req(db.DateTime(timezone=True), server_default=db.func.now())


def meal():
    return req(S(10))


def meal_check():
    return db.CheckConstraint("meal_type in ('breakfast','lunch','dinner')", name="meal")


def table(name, *columns, extra=(), has_meal=False, mixins=()):
    attrs = {"__tablename__": name, "id": pk(), **dict(columns)}
    args = list(extra)
    if has_meal:
        attrs["meal_type"] = meal()
        args.append(meal_check())
    attrs["__table_args__"] = tuple(args)
    return type("".join(p.title() for p in name.split("_")), (*mixins, db.Model), attrs)


def unique(*cols):
    return db.UniqueConstraint(*cols)


def check(sql, name):
    return db.CheckConstraint(sql, name=name)


def student_fk():
    # A row can only point to a student of the same college.
    return db.ForeignKeyConstraint(["institution_id", "student_id"],
                                   ["students.institution_id", "students.id"])


class SessionUser(UserMixin):
    """The session id includes a fingerprint of the password, so changing the password logs every old session out."""

    def get_id(self):
        return f"{self.id}:{hashlib.sha256(self.password_hash.encode()).hexdigest()[:16]}"


Institution = table("institutions",
    ("name", req(S(200))), ("official_name", req(S(200))), ("normalized_name", req(S(200), unique=True)),
    ("affiliation_id", req(S(60), unique=True)),
    ("status", req(S(10), server_default="pending")),
    ("capacity", req(I)), ("safety_margin", req(F, server_default="5")),
    ("created_at", now()),
    extra=[check("status in ('pending','active','suspended')", "status"),
           check("capacity > 0", "capacity"), check("safety_margin between 0 and 50", "margin")])

User = table("users",
    ("institution_id", C(I, db.ForeignKey("institutions.id"), index=True)),
    ("email", C(S(254), unique=True)), ("username", req(S(80), unique=True)),
    ("full_name", req(S(120))), ("mobile", C(S(20))), ("password_hash", req(S(256))), ("role", req(S(10))),
    extra=[unique("institution_id", "id"),
           check("role in ('admin','owner','student')", "role"),
           check("(role = 'admin') = (institution_id is null)", "tenant"),
           db.Index("uq_one_owner", "institution_id", unique=True,
                    postgresql_where=db.text("role = 'owner'"))],
    mixins=(SessionUser,))

Student = table("students",
    ("institution_id", tenant()), ("user_id", C(I, unique=True)),
    ("name", req(S(120))), ("roll_no", req(S(40))), ("department", C(S(80))),
    ("year", C(I)), ("email", C(S(254))), ("mobile", C(S(20))),
    ("activation_hash", C(S(256))), ("activation_expires", C(db.DateTime(timezone=True))),
    ("activation_failures", req(I, server_default="0")),
    ("active", req(db.Boolean, server_default=db.true())),
    extra=[unique("institution_id", "roll_no"), unique("institution_id", "id"),
           db.ForeignKeyConstraint(["institution_id", "user_id"],
                                   ["users.institution_id", "users.id"])])

Menu = table("menus",
    ("institution_id", tenant()), ("meal_date", req(db.Date)), ("name", req(db.Text)),
    ("veg", req(db.Boolean)), ("nonveg", req(db.Boolean)),
    ("special_level", req(I, server_default="0")), ("dessert", req(db.Boolean)),
    ("description", C(db.Text)), ("demand_category", req(S(10), server_default="normal")),
    has_meal=True, extra=[unique("institution_id", "meal_date", "meal_type"),
                          check("demand_category in ('low','normal','high')", "demand"),
                          check("special_level between 0 and 3", "special"), check("veg or nonveg", "diet")])

Event = table("events",
    ("institution_id", tenant()), ("name", req(S(160))), ("type", req(S(30))),
    ("start_date", req(db.Date)), ("end_date", req(db.Date)), ("impact_note", C(db.Text)),
    ("meal_type", C(S(10))), ("impact", req(S(10), server_default="unknown")),
    extra=[check("end_date >= start_date", "dates"),
           check("meal_type is null or meal_type in ('breakfast','lunch','dinner')", "meal"),
           check("impact in ('reduced','increased','none','unknown')", "impact"),
           check("type in ('exam_internal','exam_semester','festival','holiday','college_event','special_food','other')", "type")])

MealWindow = table("meal_windows",
    ("institution_id", tenant()), ("opens", req(db.Time)), ("closes", req(db.Time)),
    has_meal=True, extra=[unique("institution_id", "meal_type"), check("closes > opens", "times")])

QrCode = table("qr_codes",
    ("institution_id", tenant()), ("token_hash", req(S(128), unique=True)),
    ("revoked_at", C(db.DateTime(timezone=True))),
    extra=[db.Index("uq_one_active_qr", "institution_id", unique=True,
                    postgresql_where=db.text("revoked_at is null"))])

Attendance = table("attendance",
    ("institution_id", tenant()), ("student_id", req(I)), ("meal_date", req(db.Date)),
    ("choice", req(S(6))), ("source", req(S(10))), ("scanned_at", now()),
    has_meal=True, extra=[student_fk(), unique("student_id", "meal_date", "meal_type"),
                          check("choice in ('veg','nonveg')", "choice"),
                          check("source in ('qr','manual')", "source")])

ScanLog = table("scan_logs",
    ("institution_id", tenant()), ("student_id", req(I)), ("result", req(S(30))),
    ("ip", C(S(45))), ("at", now()), extra=[student_fk()])

Prediction = table("predictions",
    ("institution_id", tenant()), ("meal_date", req(db.Date)), ("veg", req(I)),
    ("nonveg", req(I)), ("recommended", req(I)), ("margin", req(F)),
    ("model_version", req(S(60))), ("created_at", now()),
    ("veg_recommended", req(I, server_default="0")), ("nonveg_recommended", req(I, server_default="0")),
    ("level", req(S(14), server_default="model")), ("own_numbers", req(db.Boolean, server_default=db.false())),
    has_meal=True, extra=[unique("institution_id", "meal_date", "meal_type"),
                          check("veg >= 0 and nonveg >= 0 and recommended >= 0 and veg_recommended >= 0 and nonveg_recommended >= 0", "positive"),
                          check("level in ('insufficient','preliminary','model')", "level")])

MealRecord = table("meal_records",
    ("institution_id", tenant()), ("meal_date", req(db.Date)), ("cooked", req(I)),
    ("served", req(I)), ("waste_plates", req(I)), ("waste_kg", C(F)),
    ("shortage", req(I, server_default="0")), ("notes", C(db.Text)),
    ("veg_waste_plates", C(I)), ("nonveg_waste_plates", C(I)),
    has_meal=True, extra=[unique("institution_id", "meal_date", "meal_type"),
        check("cooked >= 0 and served >= 0 and waste_plates >= 0 "
              "and waste_kg >= 0 and shortage >= 0", "positive"),
        check("waste_plates <= cooked", "waste"),
        check("coalesce(veg_waste_plates, 0) >= 0 and coalesce(nonveg_waste_plates, 0) >= 0 and "
              "coalesce(veg_waste_plates, 0) + coalesce(nonveg_waste_plates, 0) <= waste_plates", "split")])

ModelRun = table("model_runs",
    ("institution_id", tenant()), ("model", req(S(60))), ("mae", req(F)), ("mse", req(F)),
    ("rmse", req(F)), ("r2", C(F)), ("rows", req(I)), ("trained_at", now()))

AuditLog = table("audit_logs",
    ("institution_id", tenant()), ("user_id", C(I)),
    ("admin_id", C(I, db.ForeignKey("users.id"))), ("action", req(S(60))),
    ("target", C(S(120))), ("at", now()),
    extra=[check("num_nonnulls(user_id, admin_id) = 1", "actor"), db.ForeignKeyConstraint(["institution_id", "user_id"],
                                   ["users.institution_id", "users.id"])])

User.institution = db.relationship(Institution)