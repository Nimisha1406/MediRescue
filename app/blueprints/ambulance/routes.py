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

from app.blueprints.ambulance import ambulance_bp
from app.models.ambulance import Ambulance
from app.models.booking import Booking
from app.models.user import User

from app.middleware.permissions import (
    patient_required,
    ambulance_staff_required
)


# PATIENT: View available ambulances
@ambulance_bp.route("/")
@patient_required
def available_ambulances():

    ambulances = Ambulance.query.join(
        User,
        User.ambulance_id == Ambulance.id
    ).filter(
        Ambulance.status == "available",
        User.role == "ambulance_staff"
    ).all()

    return render_template(
        "ambulance/available.html",
        ambulances=ambulances
    )


# PATIENT: Book an ambulance
@ambulance_bp.route("/book", methods=["GET", "POST"])
@patient_required
def book_ambulance():

    ambulances = Ambulance.query.join(
        User,
        User.ambulance_id == Ambulance.id
    ).filter(
        Ambulance.status == "available",
        User.role == "ambulance_staff"
    ).all()

    if request.method == "POST":

        pickup = request.form.get("pickup_location", "").strip()
        destination = request.form.get("destination", "").strip()

        emergency_type = request.form.get(
            "emergency_type",
            "General"
        )

        if not pickup or not destination:
            flash("Please enter pickup and destination.", "danger")
            return redirect(url_for("ambulance.book_ambulance"))

        try:
            pickup_latitude = float(
                request.form.get("pickup_latitude")
            )

            pickup_longitude = float(
                request.form.get("pickup_longitude")
            )

        except (TypeError, ValueError):
            flash(
                "Please select a valid pickup location on the map.",
                "danger"
            )
            return redirect(url_for("ambulance.book_ambulance"))

        if not ambulances:
            flash(
                "No ambulances are currently available.",
                "warning"
            )
            return redirect(url_for("ambulance.book_ambulance"))

        selected_ambulance = ambulances[0]

        booking = Booking(
            patient_id=current_user.id,
            ambulance_id=selected_ambulance.id,
            pickup_location=pickup,
            destination=destination,
            pickup_latitude=pickup_latitude,
            pickup_longitude=pickup_longitude,
            emergency_type=emergency_type,
            status="pending"
        )

        selected_ambulance.status = "booked"

        db.session.add(booking)
        db.session.commit()

        flash(
            "Ambulance request sent successfully!",
            "success"
        )

        return redirect(url_for("ambulance.my_bookings"))

    return render_template(
        "ambulance/book.html",
        ambulances=ambulances
    )


# PATIENT: View their ambulance bookings
@ambulance_bp.route("/my-bookings")
@patient_required
def my_bookings():

    bookings = Booking.query.filter_by(
        patient_id=current_user.id
    ).order_by(
        Booking.created_at.desc()
    ).all()

    return render_template(
        "ambulance/my_bookings.html",
        bookings=bookings
    )


# AMBULANCE STAFF: View assigned booking requests
@ambulance_bp.route("/staff-dashboard")
@ambulance_staff_required
def staff_dashboard():

    if not current_user.ambulance_id:
        abort(403)

    ambulance = db.session.get(
        Ambulance,
        current_user.ambulance_id
    )

    if not ambulance:
        abort(403)

    bookings = Booking.query.filter_by(
        ambulance_id=ambulance.id
    ).order_by(
        Booking.created_at.desc()
    ).all()

    return render_template(
        "ambulance/staff_dashboard.html",
        ambulance=ambulance,
        bookings=bookings
    )


# AMBULANCE STAFF: Accept or decline a booking
@ambulance_bp.route(
    "/booking/<int:booking_id>/<action>",
    methods=["POST"]
)
@ambulance_staff_required
def update_booking(booking_id, action):

    if action not in ("accept", "decline"):
        abort(404)

    if not current_user.ambulance_id:
        abort(403)

    ambulance = db.session.get(
        Ambulance,
        current_user.ambulance_id
    )

    if not ambulance:
        abort(403)

    booking = Booking.query.filter_by(
        id=booking_id,
        ambulance_id=ambulance.id
    ).first_or_404()

    if booking.status != "pending":

        flash(
            "This booking has already been processed.",
            "warning"
        )

    elif action == "accept":

        booking.status = "accepted"
        ambulance.status = "booked"

        db.session.commit()

        flash(
            "Ambulance request accepted.",
            "success"
        )

    else:

        booking.status = "rejected"
        ambulance.status = "available"

        db.session.commit()

        flash(
            "Ambulance request declined. Vehicle is available again.",
            "success"
        )

    return redirect(url_for("ambulance.staff_dashboard"))