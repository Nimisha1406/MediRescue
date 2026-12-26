from datetime import datetime

from flask import (
    render_template,
    request,
    redirect,
    url_for,
    flash,
    abort,
    jsonify,
)
from flask_login import current_user
from sqlalchemy.exc import IntegrityError

from extensions import db
from app.blueprints.doctor import doctor_bp
from app.models.doctor import Doctor
from app.models.appointment import Appointment
from app.models.user import User
from app.middleware.permissions import (
    patient_required,
    doctor_required,
)
from app.services.notification_service import send_reschedule_email


TIME_SLOTS = [
    "09:00 AM",
    "10:00 AM",
    "11:00 AM",
    "12:00 PM",
    "02:00 PM",
    "03:00 PM",
    "04:00 PM",
    "05:00 PM",
]

ACTIVE_APPOINTMENT_STATUSES = ("pending", "approved", "rescheduled")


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


# PATIENT: Return already-booked slots for a doctor on a given date
@doctor_bp.route("/<int:doctor_id>/booked-slots")
@patient_required
def booked_slots(doctor_id):

    date_str = request.args.get("date", "").strip()
    if not date_str:
        return jsonify({"booked_slots": []})

    try:
        date_value = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"booked_slots": []})

    rows = db.session.query(Appointment.appointment_time).filter(
        Appointment.doctor_id == doctor_id,
        Appointment.appointment_date == date_value,
        Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
    ).all()

    return jsonify({"booked_slots": [row[0] for row in rows]})


# PATIENT: Book an appointment
@doctor_bp.route("/book/<int:doctor_id>", methods=["GET", "POST"])
@patient_required
def book_appointment(doctor_id):

    doctor = Doctor.query.get_or_404(doctor_id)

    if request.method == "POST":

        appointment_date = (request.form.get("appointment_date") or "").strip()
        appointment_time = (request.form.get("appointment_time") or "").strip()
        reason = request.form.get("reason", "").strip()

        if not appointment_date or not appointment_time:
            flash("Please select an appointment date and time.", "danger")
            return redirect(
                url_for("doctor.book_appointment", doctor_id=doctor_id)
            )

        if appointment_time not in TIME_SLOTS:
            flash("Please select a valid time slot.", "danger")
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
            flash("Please select today or a future date.", "danger")
            return redirect(
                url_for("doctor.book_appointment", doctor_id=doctor_id)
            )

        existing = Appointment.query.filter(
            Appointment.doctor_id == doctor.id,
            Appointment.appointment_date == date_value,
            Appointment.appointment_time == appointment_time,
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
        ).first()

        if existing:
            flash(
                "This time slot is already booked for this doctor. Please choose another date or time.",
                "warning",
            )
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

        try:
            db.session.add(appointment)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash(
                "Sorry, this time slot was just booked by another patient. Please choose another time.",
                "warning",
            )
            return redirect(
                url_for("doctor.book_appointment", doctor_id=doctor_id)
            )

        flash("Appointment request submitted successfully!", "success")

        return redirect(url_for("doctor.my_appointments"))

    return render_template(
        "doctor/book.html",
        doctor=doctor,
        today=datetime.today().strftime("%Y-%m-%d"),
        time_slots=TIME_SLOTS,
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


# DOCTOR: View registration status & only their own appointment requests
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

    status_counts = {
        "total": len(appointments),
        "pending": sum(1 for a in appointments if a.status == "pending"),
        "approved": sum(1 for a in appointments if a.status == "approved"),
        "rejected": sum(1 for a in appointments if a.status == "rejected"),
        "rescheduled": sum(1 for a in appointments if a.status == "rescheduled"),
    }

    return render_template(
        "doctor/staff_dashboard.html",
        doctor=doctor,
        user=current_user,
        appointments=appointments,
        status_counts=status_counts,
        time_slots=TIME_SLOTS,
        today=datetime.today().strftime("%Y-%m-%d"),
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

    query = Appointment.query.filter_by(
        id=appointment_id,
        doctor_id=current_user.doctor_id,
    )
    if db.engine.dialect.name == "postgresql":
        query = query.with_for_update()

    appointment = query.first_or_404()

    if appointment.status not in ("pending", "rescheduled"):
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
            message = "Appointment declined. The time slot is now available again."

        appointment.updated_at = datetime.utcnow()
        db.session.commit()
        flash(message, "success")

    return redirect(url_for("doctor.staff_dashboard"))


# DOCTOR: Shift / reschedule an appointment to another date or time
@doctor_bp.route(
    "/appointment/<int:appointment_id>/reschedule",
    methods=["POST"]
)
@doctor_required
def reschedule_appointment(appointment_id):

    if not current_user.doctor_id:
        abort(403)

    doctor = db.session.get(Doctor, current_user.doctor_id)
    if not doctor:
        abort(403)

    query = Appointment.query.filter_by(
        id=appointment_id,
        doctor_id=doctor.id,
    )
    if db.engine.dialect.name == "postgresql":
        query = query.with_for_update()

    appointment = query.first_or_404()

    if appointment.status not in ("pending", "approved", "rescheduled"):
        flash("Declined appointments cannot be rescheduled.", "warning")
        return redirect(url_for("doctor.staff_dashboard"))

    new_date = request.form.get("new_date", "").strip()
    new_time = request.form.get("new_time", "").strip()
    staff_note = request.form.get("staff_note", "").strip()

    if not new_date or not new_time:
        flash("Please select a new date and time.", "danger")
        return redirect(url_for("doctor.staff_dashboard"))

    if new_time not in TIME_SLOTS:
        flash("Please select a valid time slot.", "danger")
        return redirect(url_for("doctor.staff_dashboard"))

    try:
        date_value = datetime.strptime(new_date, "%Y-%m-%d").date()
    except ValueError:
        flash("Invalid date selected.", "danger")
        return redirect(url_for("doctor.staff_dashboard"))

    if date_value < datetime.today().date():
        flash("Please select today or a future date.", "danger")
        return redirect(url_for("doctor.staff_dashboard"))

    conflict = Appointment.query.filter(
        Appointment.doctor_id == doctor.id,
        Appointment.id != appointment.id,
        Appointment.appointment_date == date_value,
        Appointment.appointment_time == new_time,
        Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
    ).first()

    if conflict:
        flash(
            f"Cannot shift to {date_value.strftime('%d-%m-%Y')} at {new_time} because another patient already has that slot.",
            "warning",
        )
        return redirect(url_for("doctor.staff_dashboard"))

    # Preserve original requested date/time the first time it is shifted
    if appointment.original_date is None:
        appointment.original_date = appointment.appointment_date
    if appointment.original_time is None:
        appointment.original_time = appointment.appointment_time

    appointment.appointment_date = date_value
    appointment.appointment_time = new_time
    appointment.staff_note = staff_note or None
    appointment.status = "rescheduled"
    appointment.updated_at = datetime.utcnow()

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash(
            "That date and time slot was just booked by another patient. Please pick another slot.",
            "warning",
        )
        return redirect(url_for("doctor.staff_dashboard"))

    send_reschedule_email(
        patient=appointment.patient,
        item_type="Doctor Appointment",
        item_title=f"{doctor.name} ({doctor.specialty})",
        new_date=date_value,
        new_time=new_time,
        staff_note=staff_note,
    )

    flash(
        f"Appointment shifted to {date_value.strftime('%d-%m-%Y')} at {new_time}.",
        "info"
    )
    return redirect(url_for("doctor.staff_dashboard"))
