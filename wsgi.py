"""Production WSGI entry point for Gunicorn / Waitress."""

from app import create_app
from database import init_database

app = create_app()
init_database(app)
