from getpass import getpass
from app import create_app
from app.models.user import User

app = create_app()

with app.app_context():
    email = input("Enter admin email: ").strip().lower()
    password = getpass("Enter admin password: ")

    user = User.query.filter_by(email=email).first()

    print("Account found:", user is not None)

    if user:
        print("Role:", user.role)
        print("Password matches:", user.check_password(password))