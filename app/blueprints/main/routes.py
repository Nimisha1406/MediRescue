from flask import render_template, redirect, url_for
from flask_login import current_user, login_required

from app.blueprints.main import main_bp


def role_dashboard(user):
    if user.role == "admin":
        return redirect(url_for("admin.dashboard"))

    elif user.role == "doctor":
        return redirect(url_for("doctor.staff_dashboard"))

    elif user.role == "ambulance_staff":
        return redirect(url_for("ambulance.staff_dashboard"))

    else:
        return redirect(url_for("patient.dashboard"))


@main_bp.route("/")
def home():
    if current_user.is_authenticated:
        return role_dashboard(current_user)

    return render_template("main/welcome.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    return role_dashboard(current_user)