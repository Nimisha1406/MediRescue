from flask import render_template
from flask_login import current_user

from app.blueprints.patient import patient_bp
from app.middleware.permissions import patient_required


@patient_bp.route("/dashboard")
@patient_required
def dashboard():

    return render_template(
        "main/dashboard.html",
        user=current_user
    )


@patient_bp.route("/profile")
@patient_required
def profile():

    return render_template(
        "patient/profile.html",
        user=current_user
    )