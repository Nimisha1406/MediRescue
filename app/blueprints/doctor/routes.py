from datetime import datetime

from flask import (
    render_template,
    request,
    redirect,
    url_for,
    flash,
    abort
)

from flask_login import current_user
from extensions import db

from app.blueprints.doctor import doctor_bp
from app.models.doctor import Doctor
from app.models.appointment import Appointment
from app.models.user import User

from app.middleware.permissions import (
    patient_required,
    doctor_required
)


# PATIENT: View available doctors
@doctor_bp.route("/")
@patient_required
def doctor_list():

    doctors = Doctor.query.join(
        User,
        User.doctor_id == Doctor.id
    ).filter(
        User.role == "doctor"
    ).all()

    return render_template(
        "doctor/list.html",
        doctors=doctors
    )


# PATIENT: Book an appointment
@doctor_bp.route("/book/<int:doctor_id>", methods=["GET", "POST"])
@patient_required
def book_appointment(doctor_id):

    doctor = Doctor.query.get_or_404(doctor_id)

    if request.method == "POST":

        appointment_date = request.form.get("appointment_date")
        appointment_time = request.form.get("appointment_time")
        reason = request.form.get("reason", "").strip()

        if not appointment_date or not appointment_time:
            flash("Please select an appointment date and time.", "danger")
            return redirect(
                url_for("doctor.book_appointment", doctor_id=doctor_id)
            )

        try:
            date_value = datetime.strptime(
                appointment_date, "%Y-%m-%d"
            ).date()

        except ValueError:
            flash("Invalid appointment date.", "danger")
            return redirect(
                url_for("doctor.book_appointment", doctor_id=doctor_id)
            )

        if date_value < datetime.today().date():
            flash("Please select a future date.", "danger")
            return redirect(
                url_for("doctor.book_appointment", doctor_id=doctor_id)
            )

        appointment = Appointment(
            patient_id=current_user.id,
            doctor_id=doctor.id,
            appointment_date=date_value,
            appointment_time=appointment_time,
            reason=reason,
            status="pending"
        )

        db.session.add(appointment)
        db.session.commit()

        flash("Appointment request submitted successfully!", "success")

        return redirect(url_for("doctor.my_appointments"))

    return render_template(
        "doctor/book.html",
        doctor=doctor,
        today=datetime.today().strftime("%Y-%m-%d")
    )


# PATIENT: View their appointments
@doctor_bp.route("/my-appointments")
@patient_required
def my_appointments():

    appointments = Appointment.query.filter_by(
        patient_id=current_user.id
    ).order_by(
        Appointment.created_at.desc()
    ).all()

    return render_template(
        "doctor/appointments.html",
        appointments=appointments
    )


# DOCTOR: View only their own appointment requests
@doctor_bp.route("/staff-dashboard")
@doctor_required
def staff_dashboard():

    if not current_user.doctor_id:
        abort(403)

    doctor = db.session.get(
        Doctor,
        current_user.doctor_id
    )

    if not doctor:
        abort(403)

    appointments = Appointment.query.filter_by(
        doctor_id=doctor.id
    ).order_by(
        Appointment.created_at.desc()
    ).all()

    return render_template(
        "doctor/staff_dashboard.html",
        doctor=doctor,
        appointments=appointments
    )


# DOCTOR: Accept or decline an appointment
@doctor_bp.route(
    "/appointment/<int:appointment_id>/<action>",
    methods=["POST"]
)
@doctor_required
def update_appointment(appointment_id, action):

    if action not in ("accept", "decline"):
        abort(404)

    if not current_user.doctor_id:
        abort(403)

    appointment = Appointment.query.filter_by(
        id=appointment_id,
        doctor_id=current_user.doctor_id
    ).first_or_404()

    if appointment.status != "pending":

        flash(
            "This appointment request has already been processed.",
            "warning"
        )

    else:

        if action == "accept":
            appointment.status = "approved"
            message = "Appointment accepted."

        else:
            appointment.status = "rejected"
            message = "Appointment declined."

        db.session.commit()
        flash(message, "success")

    return redirect(url_for("doctor.staff_dashboard"))