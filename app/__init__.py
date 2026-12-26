import os
import secrets

from flask import Flask, session
from flask_login import current_user, logout_user

from config import Config
from extensions import db, login_manager, csrf, mail


def create_app():

    app = Flask(__name__)

    # Load configuration
    app.config.from_object(Config)

    # Set SERVER_BOOT_ID in environment when running multiple WSGI workers;
    # otherwise a fresh ID is generated on each server restart.
    app.config["SERVER_BOOT_ID"] = (
        os.getenv("SERVER_BOOT_ID") or secrets.token_hex(16)
    )

    # Initialize extensions
    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    mail.init_app(app)

    # Import models
    from app.models.user import User

    # Configure user loader
    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.before_request
    def enforce_session_lifetime():
        session.permanent = False
        if current_user.is_authenticated:
            if session.get("server_boot_id") != app.config["SERVER_BOOT_ID"]:
                logout_user()
                session.clear()

    # Import blueprints
    from app.blueprints.auth import auth_bp
    from app.blueprints.main import main_bp
    from app.blueprints.patient import patient_bp
    from app.blueprints.ambulance import ambulance_bp
    from app.blueprints.doctor import doctor_bp
    from app.blueprints.admin import admin_bp

    # Register blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(
        patient_bp,
        url_prefix="/patient"
    )
    app.register_blueprint(
        ambulance_bp,
        url_prefix="/ambulance"
    )
    app.register_blueprint(
        doctor_bp,
        url_prefix="/doctor"
    )
    app.register_blueprint(
        admin_bp,
        url_prefix="/admin"
    )

    return app