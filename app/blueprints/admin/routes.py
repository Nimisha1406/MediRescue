import secrets

from flask import render_template, redirect, url_for, flash, request

from extensions import db
from app.blueprints.admin import admin_bp
from app.models.user import User
from app.models.ambulance import Ambulance
from app.models.doctor import Doctor
from app.models.booking import Booking
from app.models.appointment import Appointment
from app.middleware.permissions import admin_required
from app.services.notification_service import (
    generate_staff_setup_token,
    send_staff_registration_email,
)


def _create_staff_user(role, email, doctor=None, ambulance=None):
    """Create a staff login account with a one-time password setup link sent via email."""

    if not email:
        return None, "Please enter a valid login email."

    if User.query.filter_by(email=email).first():
        return None, "This login email is already registered."

    if role == "doctor":
        if not doctor:
            return None, "Please select a valid doctor."
        if User.query.filter_by(doctor_id=doctor.id).first():
            return None, "This doctor already has a login account."

        staff = User(
            name=doctor.name,
            email=email,
            phone=doctor.phone,
            role="doctor",
            doctor_id=doctor.id,
            is_email_verified=True,
        )
        role_label = "Doctor"
        profile_summary = f"{doctor.name} ({doctor.specialty})"
    else:
        if not ambulance:
            return None, "Please select a valid ambulance."
        if User.query.filter_by(ambulance_id=ambulance.id).first():
            return None, "This ambulance already has a staff account."

        staff = User(
            name=ambulance.driver_name,
            email=email,
            phone=ambulance.phone,
            role="ambulance_staff",
            ambulance_id=ambulance.id,
            is_email_verified=True,
        )
        role_label = "Ambulance Staff"
        profile_summary = f"{ambulance.vehicle_no} - {ambulance.driver_name}"

    # Assign an unguessable random password until the staff member uses the one-time email link
    staff.set_password(secrets.token_urlsafe(32))
    db.session.add(staff)
    db.session.commit()

    setup_token = generate_staff_setup_token(staff)
    email_sent = send_staff_registration_email(
        staff,
        role_label,
        profile_summary,
        setup_token=setup_token,
    )
    return (staff, email_sent), None


def _parse_doctor_form(form):
    """Validate and build a Doctor instance from form fields."""

    name = form.get("name", "").strip()
    specialty = form.get("specialty", "").strip()
    qualification = form.get("qualification", "").strip()
    phone = form.get("phone", "").strip()
    email = form.get("doctor_email", "").strip().lower() or None
    availability = form.get("availability", "Available").strip() or "Available"

    if not all([name, specialty, qualification, phone]):
        return None, "Please fill in doctor name, specialty, qualification, and phone."

    if email and Doctor.query.filter_by(email=email).first():
        return None, "A doctor with this email already exists."

    try:
        consultation_fee = float(form.get("consultation_fee", 500))
        if consultation_fee < 0:
            raise ValueError
    except (TypeError, ValueError):
        return None, "Please enter a valid non-negative consultation fee."

    try:
        experience = int(form.get("experience", 0) or 0)
        if experience < 0:
            raise ValueError
    except (TypeError, ValueError):
        return None, "Please enter a valid non-negative experience value."

    doctor = Doctor(
        name=name,
        specialty=specialty,
        qualification=qualification,
        phone=phone,
        email=email,
        consultation_fee=consultation_fee,
        experience=experience,
        availability=availability,
    )
    return doctor, None


def _parse_ambulance_form(form):
    """Validate and build an Ambulance instance from form fields."""

    vehicle_no = form.get("vehicle_no", "").strip().upper()
    driver_name = form.get("driver_name", "").strip()
    phone = form.get("phone", "").strip()
    status = form.get("status", "available").strip()

    if not all([vehicle_no, driver_name, phone]):
        return None, "Please fill in vehicle number, driver name, and phone."

    if Ambulance.query.filter_by(vehicle_no=vehicle_no).first():
        return None, "An ambulance with this vehicle number already exists."

    if status not in ("available", "maintenance"):
        status = "available"

    try:
        latitude = float(form.get("latitude", 23.6889))
        longitude = float(form.get("longitude", 86.9661))
    except (TypeError, ValueError):
        return None, "Please enter valid numeric latitude and longitude."

    ambulance = Ambulance(
        vehicle_no=vehicle_no,
        driver_name=driver_name,
        phone=phone,
        latitude=latitude,
        longitude=longitude,
        status=status,
    )
    return ambulance, None


@admin_bp.route("/dashboard")
@admin_required
def dashboard():

    total_users = User.query.filter_by(role="patient").count()
    total_ambulances = Ambulance.query.count()
    available_ambulances = Ambulance.query.filter_by(status="available").count()
    total_doctors = Doctor.query.count()

    registered_doctors = User.query.filter(
        User.role == "doctor",
        User.doctor_id.isnot(None)
    ).count()

    registered_ambulances = User.query.filter(
        User.role == "ambulance_staff",
        User.ambulance_id.isnot(None)
    ).count()

    booking_counts = {
        "total": Booking.query.count(),
        "pending": Booking.query.filter_by(status="pending").count(),
        "accepted": Booking.query.filter_by(status="accepted").count(),
        "rejected": Booking.query.filter_by(status="rejected").count(),
        "rescheduled": Booking.query.filter_by(status="rescheduled").count(),
    }

    appointment_counts = {
        "total": Appointment.query.count(),
        "pending": Appointment.query.filter_by(status="pending").count(),
        "approved": Appointment.query.filter_by(status="approved").count(),
        "rejected": Appointment.query.filter_by(status="rejected").count(),
        "rescheduled": Appointment.query.filter_by(status="rescheduled").count(),
    }

    recent_bookings = Booking.query.order_by(
        Booking.created_at.desc()
    ).limit(10).all()

    recent_appointments = Appointment.query.order_by(
        Appointment.created_at.desc()
    ).limit(10).all()

    return render_template(
        "admin/dashboard.html",
        total_users=total_users,
        total_ambulances=total_ambulances,
        available_ambulances=available_ambulances,
        registered_ambulances=registered_ambulances,
        total_doctors=total_doctors,
        registered_doctors=registered_doctors,
        booking_counts=booking_counts,
        appointment_counts=appointment_counts,
        total_bookings=booking_counts["total"],
        total_appointments=appointment_counts["total"],
        recent_bookings=recent_bookings,
        recent_appointments=recent_appointments,
    )


@admin_bp.route("/doctors", methods=["GET", "POST"])
@admin_required
def manage_doctors():

    if request.method == "POST":
        doctor, error = _parse_doctor_form(request.form)
        if error:
            flash(error, "danger")
            return redirect(url_for("admin.manage_doctors"))

        create_login = request.form.get("create_login") == "on"
        login_email = request.form.get("login_email", "").strip().lower()

        if create_login:
            if not login_email:
                login_email = doctor.email or ""
            if not login_email:
                flash(
                    "To create a login account, please provide a login email or profile email.",
                    "danger",
                )
                return redirect(url_for("admin.manage_doctors"))
            if User.query.filter_by(email=login_email).first():
                flash("This login email is already registered.", "danger")
                return redirect(url_for("admin.manage_doctors"))

        db.session.add(doctor)
        db.session.commit()

        if create_login:
            result, staff_error = _create_staff_user(
                role="doctor",
                email=login_email,
                doctor=doctor,
            )
            if staff_error:
                flash(f"Doctor added, but login creation failed: {staff_error}", "warning")
            else:
                _, email_sent = result
                if email_sent:
                    flash(
                        f"Doctor {doctor.name} added! A one-time password setup link was emailed to {login_email}.",
                        "success",
                    )
                else:
                    flash(
                        f"Doctor {doctor.name} added and login created, but the setup email could not be sent. Use 'Resend Link' once email is available.",
                        "warning",
                    )
        else:
            flash(
                f"Doctor {doctor.name} added! Create a login account to make them visible to patients.",
                "success",
            )

        return redirect(url_for("admin.manage_doctors"))

    doctors = Doctor.query.order_by(Doctor.id.desc()).all()
    return render_template("admin/doctors.html", doctors=doctors)


@admin_bp.route("/doctors/<int:doctor_id>/resend-invite", methods=["POST"])
@admin_required
def resend_doctor_invite(doctor_id):

    doctor = db.session.get(Doctor, doctor_id)
    if not doctor or not doctor.staff_user:
        flash("No login account found for this doctor.", "danger")
        return redirect(url_for("admin.manage_doctors"))

    staff = doctor.staff_user
    setup_token = generate_staff_setup_token(staff)
    email_sent = send_staff_registration_email(
        staff,
        "Doctor",
        f"{doctor.name} ({doctor.specialty})",
        setup_token=setup_token,
    )

    if email_sent:
        flash(f"A fresh password setup link has been sent to {staff.email}.", "success")
    else:
        flash(f"Could not send setup email to {staff.email}. Please check SMTP settings.", "warning")

    return redirect(url_for("admin.manage_doctors"))


@admin_bp.route("/doctors/<int:doctor_id>/remove-staff", methods=["POST"])
@admin_required
def remove_doctor_staff(doctor_id):

    doctor = db.session.get(Doctor, doctor_id)
    if not doctor or not doctor.staff_user:
        flash("This doctor does not have a linked login account.", "warning")
        return redirect(url_for("admin.manage_doctors"))

    staff = doctor.staff_user
    if (
        Appointment.query.filter_by(patient_id=staff.id).count() > 0
        or Booking.query.filter_by(patient_id=staff.id).count() > 0
    ):
        flash("Cannot remove this login account because it has patient records attached.", "danger")
        return redirect(url_for("admin.manage_doctors"))

    db.session.delete(staff)
    db.session.commit()
    flash(
        f"Login account removed for {doctor.name}. The doctor profile and appointment history were kept.",
        "info",
    )
    return redirect(url_for("admin.manage_doctors"))


@admin_bp.route("/doctors/<int:doctor_id>/delete", methods=["POST"])
@admin_required
def delete_doctor(doctor_id):

    doctor = db.session.get(Doctor, doctor_id)
    if not doctor:
        flash("Doctor not found.", "danger")
        return redirect(url_for("admin.manage_doctors"))

    appointment_count = Appointment.query.filter_by(doctor_id=doctor.id).count()
    if appointment_count > 0:
        flash(
            f"Cannot delete {doctor.name} because they have {appointment_count} appointment record(s). Remove their login account instead to hide them from patients while keeping history.",
            "warning",
        )
        return redirect(url_for("admin.manage_doctors"))

    staff = doctor.staff_user
    if staff:
        db.session.delete(staff)

    name = doctor.name
    db.session.delete(doctor)
    db.session.commit()

    flash(f"Doctor {name} and their linked login account have been removed.", "success")
    return redirect(url_for("admin.manage_doctors"))


@admin_bp.route("/ambulances", methods=["GET", "POST"])
@admin_required
def manage_ambulances():

    if request.method == "POST":
        ambulance, error = _parse_ambulance_form(request.form)
        if error:
            flash(error, "danger")
            return redirect(url_for("admin.manage_ambulances"))

        create_login = request.form.get("create_login") == "on"
        login_email = request.form.get("login_email", "").strip().lower()

        if create_login:
            if not login_email:
                flash(
                    "To create a staff login account, please provide a login email.",
                    "danger",
                )
                return redirect(url_for("admin.manage_ambulances"))
            if User.query.filter_by(email=login_email).first():
                flash("This login email is already registered.", "danger")
                return redirect(url_for("admin.manage_ambulances"))

        db.session.add(ambulance)
        db.session.commit()

        if create_login:
            result, staff_error = _create_staff_user(
                role="ambulance_staff",
                email=login_email,
                ambulance=ambulance,
            )
            if staff_error:
                flash(f"Ambulance added, but login creation failed: {staff_error}", "warning")
            else:
                _, email_sent = result
                if email_sent:
                    flash(
                        f"Ambulance {ambulance.vehicle_no} added! A one-time password setup link was emailed to {login_email}.",
                        "success",
                    )
                else:
                    flash(
                        f"Ambulance {ambulance.vehicle_no} added and login created, but the setup email could not be sent. Use 'Resend Link' once email is available.",
                        "warning",
                    )
        else:
            flash(
                f"Ambulance {ambulance.vehicle_no} added! Create a login account to make it bookable by patients.",
                "success",
            )

        return redirect(url_for("admin.manage_ambulances"))

    ambulances = Ambulance.query.order_by(Ambulance.id.desc()).all()
    return render_template("admin/ambulances.html", ambulances=ambulances)


@admin_bp.route("/ambulances/<int:ambulance_id>/resend-invite", methods=["POST"])
@admin_required
def resend_ambulance_invite(ambulance_id):

    ambulance = db.session.get(Ambulance, ambulance_id)
    if not ambulance or not ambulance.staff_user:
        flash("No login account found for this ambulance.", "danger")
        return redirect(url_for("admin.manage_ambulances"))

    staff = ambulance.staff_user
    setup_token = generate_staff_setup_token(staff)
    email_sent = send_staff_registration_email(
        staff,
        "Ambulance Staff",
        f"{ambulance.vehicle_no} - {ambulance.driver_name}",
        setup_token=setup_token,
    )

    if email_sent:
        flash(f"A fresh password setup link has been sent to {staff.email}.", "success")
    else:
        flash(f"Could not send setup email to {staff.email}. Please check SMTP settings.", "warning")

    return redirect(url_for("admin.manage_ambulances"))


@admin_bp.route("/ambulances/<int:ambulance_id>/remove-staff", methods=["POST"])
@admin_required
def remove_ambulance_staff(ambulance_id):

    ambulance = db.session.get(Ambulance, ambulance_id)
    if not ambulance or not ambulance.staff_user:
        flash("This ambulance does not have a linked staff login account.", "warning")
        return redirect(url_for("admin.manage_ambulances"))

    staff = ambulance.staff_user
    if (
        Appointment.query.filter_by(patient_id=staff.id).count() > 0
        or Booking.query.filter_by(patient_id=staff.id).count() > 0
    ):
        flash("Cannot remove this login account because it has patient records attached.", "danger")
        return redirect(url_for("admin.manage_ambulances"))

    db.session.delete(staff)
    db.session.commit()
    flash(
        f"Staff login account removed for {ambulance.vehicle_no}. The ambulance record and booking history were kept.",
        "info",
    )
    return redirect(url_for("admin.manage_ambulances"))


@admin_bp.route("/ambulances/<int:ambulance_id>/delete", methods=["POST"])
@admin_required
def delete_ambulance(ambulance_id):

    ambulance = db.session.get(Ambulance, ambulance_id)
    if not ambulance:
        flash("Ambulance not found.", "danger")
        return redirect(url_for("admin.manage_ambulances"))

    booking_count = Booking.query.filter_by(ambulance_id=ambulance.id).count()
    if booking_count > 0:
        flash(
            f"Cannot delete {ambulance.vehicle_no} because it has {booking_count} booking record(s). Remove its staff login account instead to hide it from patients while keeping history.",
            "warning",
        )
        return redirect(url_for("admin.manage_ambulances"))

    staff = ambulance.staff_user
    if staff:
        db.session.delete(staff)

    vehicle_no = ambulance.vehicle_no
    db.session.delete(ambulance)
    db.session.commit()

    flash(f"Ambulance {vehicle_no} and its linked staff account have been removed.", "success")
    return redirect(url_for("admin.manage_ambulances"))


@admin_bp.route("/create-staff", methods=["GET", "POST"])
@admin_required
def create_staff():

    doctors = Doctor.query.order_by(Doctor.name.asc()).all()
    ambulances = Ambulance.query.order_by(Ambulance.vehicle_no.asc()).all()

    unlinked_doctors = [d for d in doctors if not d.staff_user]
    unlinked_ambulances = [a for a in ambulances if not a.staff_user]

    preselected_role = request.args.get("role", "")
    preselected_doctor_id = request.args.get("doctor_id", type=int)
    preselected_ambulance_id = request.args.get("ambulance_id", type=int)

    if request.method == "POST":

        role = request.form.get("role")
        mode = request.form.get("mode", "existing")
        email = request.form.get("email", "").strip().lower()

        if role not in ("doctor", "ambulance_staff"):
            flash("Invalid staff role.", "danger")
            return redirect(url_for("admin.create_staff"))

        if mode not in ("existing", "new"):
            mode = "existing"

        if not email:
            flash("Please enter a valid login email.", "danger")
            return redirect(url_for("admin.create_staff"))

        if User.query.filter_by(email=email).first():
            flash("This login email is already registered.", "danger")
            return redirect(url_for("admin.create_staff"))

        doctor = None
        ambulance = None

        if role == "doctor":
            if mode == "new":
                doctor, error = _parse_doctor_form(request.form)
                if error:
                    flash(error, "danger")
                    return redirect(url_for("admin.create_staff"))
                db.session.add(doctor)
                db.session.commit()
            else:
                doctor_id = request.form.get("doctor_id", type=int)
                doctor = db.session.get(Doctor, doctor_id)
                if not doctor:
                    flash("Please select a valid doctor.", "danger")
                    return redirect(url_for("admin.create_staff"))
        else:
            if mode == "new":
                ambulance, error = _parse_ambulance_form(request.form)
                if error:
                    flash(error, "danger")
                    return redirect(url_for("admin.create_staff"))
                db.session.add(ambulance)
                db.session.commit()
            else:
                ambulance_id = request.form.get("ambulance_id", type=int)
                ambulance = db.session.get(Ambulance, ambulance_id)
                if not ambulance:
                    flash("Please select a valid ambulance.", "danger")
                    return redirect(url_for("admin.create_staff"))

        result, staff_error = _create_staff_user(
            role=role,
            email=email,
            doctor=doctor,
            ambulance=ambulance,
        )

        if staff_error:
            flash(staff_error, "warning")
            return redirect(url_for("admin.create_staff"))

        _, email_sent = result
        if email_sent:
            flash(
                f"Staff account created! A one-time password setup link was emailed to {email}.",
                "success",
            )
        else:
            flash(
                "Staff account created, but the setup email could not be sent. Use 'Resend Link' from Manage Doctors / Manage Ambulances once SMTP is configured.",
                "warning",
            )

        return redirect(url_for("admin.create_staff"))

    return render_template(
        "admin/create_staff.html",
        doctors=unlinked_doctors,
        ambulances=unlinked_ambulances,
        all_doctors_count=len(doctors),
        all_ambulances_count=len(ambulances),
        preselected_role=preselected_role,
        preselected_doctor_id=preselected_doctor_id,
        preselected_ambulance_id=preselected_ambulance_id,
    )


@admin_bp.route("/appointments")
@admin_required
def appointments():

    status_filter = request.args.get("status", "all").strip().lower()
    allowed_statuses = ("pending", "approved", "rejected", "rescheduled")

    query = Appointment.query
    if status_filter in allowed_statuses:
        query = query.filter_by(status=status_filter)
    else:
        status_filter = "all"

    items = query.order_by(Appointment.created_at.desc()).all()

    counts = {
        "all": Appointment.query.count(),
        "pending": Appointment.query.filter_by(status="pending").count(),
        "approved": Appointment.query.filter_by(status="approved").count(),
        "rejected": Appointment.query.filter_by(status="rejected").count(),
        "rescheduled": Appointment.query.filter_by(status="rescheduled").count(),
    }

    return render_template(
        "admin/appointments.html",
        appointments=items,
        status_filter=status_filter,
        counts=counts,
    )


@admin_bp.route("/bookings")
@admin_required
def bookings():

    status_filter = request.args.get("status", "all").strip().lower()
    allowed_statuses = ("pending", "accepted", "rejected", "rescheduled")

    query = Booking.query
    if status_filter in allowed_statuses:
        query = query.filter_by(status=status_filter)
    else:
        status_filter = "all"

    items = query.order_by(Booking.created_at.desc()).all()

    counts = {
        "all": Booking.query.count(),
        "pending": Booking.query.filter_by(status="pending").count(),
        "accepted": Booking.query.filter_by(status="accepted").count(),
        "rejected": Booking.query.filter_by(status="rejected").count(),
        "rescheduled": Booking.query.filter_by(status="rescheduled").count(),
    }

    return render_template(
        "admin/bookings.html",
        bookings=items,
        status_filter=status_filter,
        counts=counts,
    )
