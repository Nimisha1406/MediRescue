from flask import render_template, redirect, url_for, flash
from flask_login import login_required, current_user

from app.blueprints.admin import admin_bp

from app.models.user import User
from app.models.ambulance import Ambulance
from app.models.doctor import Doctor
from app.models.booking import Booking
from app.models.appointment import Appointment


def admin_required():
    return (
        current_user.is_authenticated
        and current_user.role == "admin"
    )


@admin_bp.route("/dashboard")
@login_required
def dashboard():

    if not admin_required():
        flash(
            "You are not authorized to access the admin dashboard.",
            "danger"
        )
        return redirect(url_for("main.dashboard"))

    total_users = User.query.filter_by(
        role="patient"
    ).count()

    total_ambulances = Ambulance.query.count()

    available_ambulances = Ambulance.query.filter_by(
        status="available"
    ).count()

    total_doctors = Doctor.query.count()

    total_bookings = Booking.query.count()

    total_appointments = Appointment.query.count()

    recent_bookings = Booking.query.order_by(
        Booking.created_at.desc()
    ).limit(5).all()

    recent_appointments = Appointment.query.order_by(
        Appointment.created_at.desc()
    ).limit(5).all()

    return render_template(
        "admin/dashboard.html",
        total_users=total_users,
        total_ambulances=total_ambulances,
        available_ambulances=available_ambulances,
        total_doctors=total_doctors,
        total_bookings=total_bookings,
        total_appointments=total_appointments,
        recent_bookings=recent_bookings,
        recent_appointments=recent_appointments
    )
    
    @admin_bp.route("/create-staff", methods=["GET", "POST"])
    
    @login_required
    def create_staff():
        if not admin_required():
            abort(403)

    doctors = Doctor.query.all()
    ambulances = Ambulance.query.all()

    if request.method == "POST":

        role = request.form.get("role")
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if role not in ("doctor", "ambulance_staff"):
            flash("Invalid staff role.", "danger")
            return redirect(url_for("admin.create_staff"))

        if not email or len(password) < 8:
            flash("Enter a valid email and password of at least 8 characters.", "danger")
            return redirect(url_for("admin.create_staff"))

        if User.query.filter_by(email=email).first():
            flash("This email is already registered.", "danger")
            return redirect(url_for("admin.create_staff"))

        if role == "doctor":

            doctor_id = request.form.get("doctor_id", type=int)
            doctor = db.session.get(Doctor, doctor_id)

            if not doctor:
                flash("Please select a valid doctor.", "danger")
                return redirect(url_for("admin.create_staff"))

            if User.query.filter_by(doctor_id=doctor.id).first():
                flash("This doctor already has a login account.", "warning")
                return redirect(url_for("admin.create_staff"))

            staff = User(
                name=doctor.name,
                email=email,
                phone=doctor.phone,
                role="doctor",
                doctor_id=doctor.id,
                is_email_verified=True
            )

        else:

            ambulance_id = request.form.get("ambulance_id", type=int)
            ambulance = db.session.get(Ambulance, ambulance_id)

            if not ambulance:
                flash("Please select a valid ambulance.", "danger")
                return redirect(url_for("admin.create_staff"))

            if User.query.filter_by(ambulance_id=ambulance.id).first():
                flash("This ambulance already has a staff account.", "warning")
                return redirect(url_for("admin.create_staff"))

            staff = User(
                name=ambulance.driver_name,
                email=email,
                phone=ambulance.phone,
                role="ambulance_staff",
                ambulance_id=ambulance.id,
                is_email_verified=True
            )

        staff.set_password(password)

        db.session.add(staff)
        db.session.commit()

        flash("Staff account created successfully.", "success")
        return redirect(url_for("admin.create_staff"))

    return render_template(
        "admin/create_staff.html",
        doctors=doctors,
        ambulances=ambulances
    )