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
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from app.blueprints.ambulance import ambulance_bp
from app.models.ambulance import Ambulance
from app.models.booking import Booking
from app.models.user import User
from app.middleware.permissions import (
    patient_required,
    ambulance_staff_required,
)
from app.services.notification_service import send_reschedule_email
from app.services.geocoding_service import (
    geocode_location,
    geocode_best,
    reverse_geocode,
)
from app.services.routing_service import calculate_route
from app.utils.distance import haversine_distance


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


def _parse_coordinates(lat_raw, lon_raw):
    """Parse float lat/lon pair and check basic geographic bounds."""
    try:
        lat = float(lat_raw)
        lon = float(lon_raw)
    except (TypeError, ValueError):
        return None, None

    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None, None

    return lat, lon


# PATIENT: Forward geocoding API (address -> coordinates)
@ambulance_bp.route("/api/geocode")
@patient_required
def api_geocode():
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"results": []})
    bias_lat, bias_lon = _parse_coordinates(
        request.args.get("bias_lat"),
        request.args.get("bias_lon"),
    )
    return jsonify(
        {
            "results": geocode_location(
                query,
                limit=5,
                bias_lat=bias_lat,
                bias_lon=bias_lon,
            )
        }
    )


# PATIENT: Reverse geocoding API (coordinates -> address)
@ambulance_bp.route("/api/reverse-geocode")
@patient_required
def api_reverse_geocode():
    lat, lon = _parse_coordinates(
        request.args.get("lat"),
        request.args.get("lon"),
    )
    if lat is None or lon is None:
        return jsonify({"result": None}), 400
    return jsonify({"result": reverse_geocode(lat, lon)})


# PATIENT: Route preview API (pickup -> destination)
@ambulance_bp.route("/api/route")
@patient_required
def api_route():
    p_lat, p_lon = _parse_coordinates(
        request.args.get("pickup_lat"),
        request.args.get("pickup_lon"),
    )
    d_lat, d_lon = _parse_coordinates(
        request.args.get("dest_lat"),
        request.args.get("dest_lon"),
    )
    if None in (p_lat, p_lon, d_lat, d_lon):
        return jsonify({"error": "Invalid coordinates"}), 400

    route = calculate_route(p_lat, p_lon, d_lat, d_lon)
    if not route:
        return jsonify({"error": "Route unavailable"}), 404
    return jsonify(route)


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

        pickup_latitude, pickup_longitude = _parse_coordinates(
            request.form.get("pickup_latitude"),
            request.form.get("pickup_longitude"),
        )
        if pickup_latitude is None or pickup_longitude is None:
            pickup_match = geocode_best(pickup)
            if pickup_match:
                pickup_latitude = pickup_match["lat"]
                pickup_longitude = pickup_match["lon"]
            else:
                flash(
                    "Could not find coordinates for the pickup location. Please search and select it on the map.",
                    "danger",
                )
                return redirect(url_for("ambulance.book_ambulance"))

        destination_latitude, destination_longitude = _parse_coordinates(
            request.form.get("destination_latitude"),
            request.form.get("destination_longitude"),
        )
        if destination_latitude is None or destination_longitude is None:
            dest_match = geocode_best(destination)
            if dest_match:
                destination_latitude = dest_match["lat"]
                destination_longitude = dest_match["lon"]
            else:
                flash(
                    "Could not find coordinates for the destination. Please search and select it on the map.",
                    "danger",
                )
                return redirect(url_for("ambulance.book_ambulance"))

        linked_ids = db.session.query(User.ambulance_id).filter(
            User.role == "ambulance_staff",
            User.ambulance_id.isnot(None),
        )

        available_query = Ambulance.query.filter(
            Ambulance.status == "available",
            Ambulance.id.in_(linked_ids),
        )

        # Row-level locking on PostgreSQL prevents two concurrent patients
        # from being assigned the same ambulance.
        if db.engine.dialect.name == "postgresql":
            available_query = available_query.with_for_update(skip_locked=True)

        locked_ambulances = available_query.all()

        if not locked_ambulances:
            flash(
                "No ambulances are currently available. Please try again shortly.",
                "warning",
            )
            return redirect(url_for("ambulance.book_ambulance"))

        # Assign the nearest available linked ambulance (fast in-memory Haversine)
        selected_ambulance = None
        shortest_distance = float("inf")
        for candidate in locked_ambulances:
            distance = haversine_distance(
                pickup_latitude,
                pickup_longitude,
                candidate.latitude,
                candidate.longitude,
            )
            if distance < shortest_distance:
                shortest_distance = distance
                selected_ambulance = candidate

        estimated_minutes = round((shortest_distance / 40.0) * 60, 1) if shortest_distance > 0 else 1.0

        booking = Booking(
            patient_id=current_user.id,
            ambulance_id=selected_ambulance.id,
            pickup_location=pickup,
            destination=destination,
            pickup_latitude=pickup_latitude,
            pickup_longitude=pickup_longitude,
            destination_latitude=destination_latitude,
            destination_longitude=destination_longitude,
            emergency_type=emergency_type,
            distance=shortest_distance,
            estimated_time=estimated_minutes,
            status="pending",
        )

        selected_ambulance.status = "booked"

        try:
            db.session.add(booking)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash("Could not complete booking due to a temporary conflict. Please try again.", "danger")
            return redirect(url_for("ambulance.book_ambulance"))

        flash(
            f"Ambulance {selected_ambulance.vehicle_no} requested successfully ({shortest_distance} km away)!",
            "success",
        )

        return redirect(url_for("ambulance.my_bookings"))

    ambulances_data = [
        {
            "vehicle_no": amb.vehicle_no,
            "driver_name": amb.driver_name,
            "lat": amb.latitude,
            "lon": amb.longitude,
        }
        for amb in ambulances
    ]

    return render_template(
        "ambulance/book.html",
        ambulances=ambulances,
        ambulances_data=ambulances_data,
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


# AMBULANCE STAFF: View registration status & assigned booking requests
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

    status_counts = {
        "total": len(bookings),
        "pending": sum(1 for b in bookings if b.status == "pending"),
        "accepted": sum(1 for b in bookings if b.status == "accepted"),
        "rejected": sum(1 for b in bookings if b.status == "rejected"),
        "rescheduled": sum(1 for b in bookings if b.status == "rescheduled"),
    }

    return render_template(
        "ambulance/staff_dashboard.html",
        ambulance=ambulance,
        user=current_user,
        bookings=bookings,
        status_counts=status_counts,
        time_slots=TIME_SLOTS,
        today=datetime.today().strftime("%Y-%m-%d"),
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

    amb_query = Ambulance.query.filter_by(id=current_user.ambulance_id)
    booking_query = Booking.query.filter_by(
        id=booking_id,
        ambulance_id=current_user.ambulance_id,
    )
    if db.engine.dialect.name == "postgresql":
        amb_query = amb_query.with_for_update()
        booking_query = booking_query.with_for_update()

    ambulance = amb_query.first()
    if not ambulance:
        abort(403)

    booking = booking_query.first_or_404()

    if booking.status not in ("pending", "rescheduled"):
        flash(
            "This booking has already been processed.",
            "warning"
        )
    elif action == "accept":
        booking.status = "accepted"
        booking.updated_at = datetime.utcnow()
        ambulance.status = "booked"
        db.session.commit()
        flash("Ambulance request accepted.", "success")
    else:
        booking.status = "rejected"
        booking.updated_at = datetime.utcnow()
        ambulance.status = "available"
        db.session.commit()
        flash(
            "Ambulance request declined. Vehicle is available again.",
            "success"
        )

    return redirect(url_for("ambulance.staff_dashboard"))


# AMBULANCE STAFF: Shift / reschedule a booking to another date or time
@ambulance_bp.route(
    "/booking/<int:booking_id>/reschedule",
    methods=["POST"]
)
@ambulance_staff_required
def reschedule_booking(booking_id):

    if not current_user.ambulance_id:
        abort(403)

    amb_query = Ambulance.query.filter_by(id=current_user.ambulance_id)
    booking_query = Booking.query.filter_by(
        id=booking_id,
        ambulance_id=current_user.ambulance_id,
    )
    if db.engine.dialect.name == "postgresql":
        amb_query = amb_query.with_for_update()
        booking_query = booking_query.with_for_update()

    ambulance = amb_query.first()
    if not ambulance:
        abort(403)

    booking = booking_query.first_or_404()

    if booking.status not in ("pending", "accepted", "rescheduled"):
        flash("Declined bookings cannot be rescheduled.", "warning")
        return redirect(url_for("ambulance.staff_dashboard"))

    new_date = request.form.get("new_date", "").strip()
    new_time = request.form.get("new_time", "").strip()
    staff_note = request.form.get("staff_note", "").strip()

    if not new_date or not new_time:
        flash("Please select a new date and time.", "danger")
        return redirect(url_for("ambulance.staff_dashboard"))

    try:
        date_value = datetime.strptime(new_date, "%Y-%m-%d").date()
    except ValueError:
        flash("Invalid date selected.", "danger")
        return redirect(url_for("ambulance.staff_dashboard"))

    if date_value < datetime.today().date():
        flash("Please select today or a future date.", "danger")
        return redirect(url_for("ambulance.staff_dashboard"))

    booking.scheduled_date = date_value
    booking.scheduled_time = new_time
    booking.staff_note = staff_note or None
    booking.status = "rescheduled"
    booking.updated_at = datetime.utcnow()

    db.session.commit()

    send_reschedule_email(
        patient=booking.patient,
        item_type="Ambulance Booking",
        item_title=f"{ambulance.vehicle_no} ({ambulance.driver_name})",
        new_date=date_value,
        new_time=new_time,
        staff_note=staff_note,
    )

    flash(
        f"Ambulance booking shifted to {date_value.strftime('%d-%m-%Y')} at {new_time}.",
        "info"
    )
    return redirect(url_for("ambulance.staff_dashboard"))
