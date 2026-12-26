import secrets
import threading

from flask import current_app, url_for
from flask_mail import Message
from itsdangerous import URLSafeTimedSerializer

from extensions import db, mail


INVITE_TOKEN_SALT = "staff-invite-set-password"
INVITE_EXPIRY_HOURS = 24
INVITE_MAX_AGE_SECONDS = INVITE_EXPIRY_HOURS * 60 * 60


def generate_staff_setup_token(user):
    """Create and persist a one-time signed setup token valid for 24 hours."""

    nonce = secrets.token_urlsafe(32)
    user.set_invite_token(nonce, expires_hours=INVITE_EXPIRY_HOURS)
    db.session.commit()

    serializer = URLSafeTimedSerializer(current_app.config["SECRET_KEY"])
    return serializer.dumps(
        {"uid": user.id, "nonce": nonce},
        salt=INVITE_TOKEN_SALT,
    )


def send_staff_registration_email(user, role_label, profile_summary, setup_token=None):
    """Notify a doctor or ambulance staff member and send a one-time password setup link."""

    try:
        if setup_token:
            action_url = url_for(
                "auth.set_password_from_invite",
                token=setup_token,
                _external=True,
            )
            action_text = (
                f"Set your password using this one-time link (valid for {INVITE_EXPIRY_HOURS} hours):\n"
                f"{action_url}"
            )
            action_html = (
                f"<p>Use this one-time link to set your own password "
                f"(valid for <strong>{INVITE_EXPIRY_HOURS} hours</strong>):</p>"
                f"<p><a href=\"{action_url}\" "
                f"style=\"display:inline-block;padding:10px 18px;background:#0878c9;"
                f"color:#ffffff;text-decoration:none;border-radius:6px;\">"
                f"Set Your Password</a></p>"
                f"<p style=\"font-size:12px;color:#6c7a89;\">Or copy this link into your browser:<br>{action_url}</p>"
            )
        else:
            login_url = url_for("auth.login", _external=True)
            action_text = f"You can sign in here:\n{login_url}"
            action_html = f"<p>Sign in here: <a href=\"{login_url}\">{login_url}</a></p>"

        message = Message(
            subject=f"MediRescue - Your {role_label} Account Is Registered",
            recipients=[user.email],
        )

        message.body = f"""Hello {user.name},

Your {role_label} account has been registered on MediRescue by the administrator.

Account Details:
- Role: {role_label}
- Login Email: {user.email}
- Profile: {profile_summary}

{action_text}

Once you set your password and log in, you can view your registration status and accept, decline, or shift assigned requests.

If you did not expect this email, please ignore it.

Regards,
MediRescue Team
"""

        message.html = f"""
        <div style="font-family: Arial, sans-serif; padding: 20px;">
            <h2 style="color: #0878c9;">MediRescue</h2>
            <h3>Your {role_label} Account Is Registered</h3>
            <p>Hello {user.name},</p>
            <p>Your <strong>{role_label}</strong> account has been registered on MediRescue by the administrator.</p>
            <ul>
                <li><strong>Role:</strong> {role_label}</li>
                <li><strong>Login Email:</strong> {user.email}</li>
                <li><strong>Profile:</strong> {profile_summary}</li>
            </ul>
            {action_html}
            <p>Once you set your password and log in, you can view your registration status and accept, decline, or shift assigned requests.</p>
            <p style="font-size:12px;color:#6c7a89;">If you did not expect this email, please ignore it.</p>
            <p>Regards,<br>MediRescue Team</p>
        </div>
        """

        mail.send(message)
        return True

    except Exception:
        current_app.logger.exception("Failed to send staff registration email.")
        return False


def _send_email_async(app, message):
    """Send an email in a background thread so UI requests stay fast."""
    with app.app_context():
        try:
            mail.send(message)
        except Exception:
            app.logger.exception("Failed to send async notification email.")


def send_reschedule_email(patient, item_type, item_title, new_date, new_time, staff_note=""):
    """Notify a patient that their appointment or ambulance booking was shifted."""

    try:
        date_text = new_date.strftime("%d-%m-%Y") if hasattr(new_date, "strftime") else str(new_date)
        note_text = staff_note or "No additional note provided."

        message = Message(
            subject=f"MediRescue - Your {item_type} Has Been Rescheduled",
            recipients=[patient.email],
        )

        message.body = f"""Hello {patient.name},

Your {item_type.lower()} ({item_title}) has been shifted to a new date and time.

New Date: {date_text}
New Time: {new_time}
Note: {note_text}

Please log in to MediRescue to view the updated details.

Regards,
MediRescue Team
"""

        message.html = f"""
        <div style="font-family: Arial, sans-serif; padding: 20px;">
            <h2 style="color: #0878c9;">MediRescue</h2>
            <h3>Your {item_type} Has Been Rescheduled</h3>
            <p>Hello {patient.name},</p>
            <p>Your <strong>{item_type.lower()}</strong> ({item_title}) has been shifted to a new date and time.</p>
            <ul>
                <li><strong>New Date:</strong> {date_text}</li>
                <li><strong>New Time:</strong> {new_time}</li>
                <li><strong>Note:</strong> {note_text}</li>
            </ul>
            <p>Please log in to MediRescue to view the updated details.</p>
            <p>Regards,<br>MediRescue Team</p>
        </div>
        """

        if current_app.config.get("TESTING"):
            mail.send(message)
        else:
            app = current_app._get_current_object()
            threading.Thread(
                target=_send_email_async,
                args=(app, message),
                daemon=True,
            ).start()
        return True

    except Exception:
        current_app.logger.exception("Failed to send reschedule notification email.")
        return False
