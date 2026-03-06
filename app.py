from flask import Flask, render_template, request, redirect, url_for, session
import sqlite3
import os
import requests
from dotenv import load_dotenv
from flask_mail import Mail, Message
import smtplib

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'fallback_secret_key')
API_KEY = os.getenv('WEATHER_API_KEY', '')

# ------------ EMAIL CONFIG ------------
app.config['MAIL_SERVER'] = os.getenv('MAIL_SERVER')
# Use a safe default for MAIL_PORT if not provided
app.config['MAIL_PORT'] = int(os.getenv('MAIL_PORT', '587'))
app.config['MAIL_USERNAME'] = os.getenv('MAIL_USERNAME')
app.config['MAIL_PASSWORD'] = os.getenv('MAIL_PASSWORD')

# Parse MAIL_USE_TLS / MAIL_USE_SSL from environment (accept common truthy values)
def _env_bool(name, default=False):
    val = os.getenv(name)
    if val is None:
        return default
    return str(val).strip().lower() in ('1', 'true', 'yes', 'on')

app.config['MAIL_USE_TLS'] = _env_bool('MAIL_USE_TLS', True)
app.config['MAIL_USE_SSL'] = _env_bool('MAIL_USE_SSL', False)

mail = Mail(app)

# Check SMTP availability early so contact route can fallback
def _check_smtp_credentials():
    server_name = app.config.get('MAIL_SERVER')
    port = app.config.get('MAIL_PORT')
    username = app.config.get('MAIL_USERNAME')
    password = app.config.get('MAIL_PASSWORD')
    use_tls = app.config.get('MAIL_USE_TLS')
    if not server_name or not username or not password:
        app.config['MAIL_AVAILABLE'] = False
        app.config['MAIL_ERROR'] = 'Missing mail configuration.'
        return
    try:
        smtp = smtplib.SMTP(server_name, port, timeout=10)
        smtp.ehlo()
        if use_tls:
            smtp.starttls()
            smtp.ehlo()
        smtp.login(username, password)
        smtp.quit()
        app.config['MAIL_AVAILABLE'] = True
        app.config['MAIL_ERROR'] = None
    except smtplib.SMTPAuthenticationError as e:
        app.config['MAIL_AVAILABLE'] = False
        app.config['MAIL_ERROR'] = 'SMTP authentication failed. Check MAIL_USERNAME and MAIL_PASSWORD (use Gmail App Password if needed).'
    except Exception as e:
        app.config['MAIL_AVAILABLE'] = False
        app.config['MAIL_ERROR'] = f'SMTP unavailable: {e}'


# Skip startup SMTP check to avoid delay with bad credentials
# SMTP availability will be checked on first contact form POST instead
# _check_smtp_credentials()

# Set conservative defaults (assume SMTP not working until proven)
app.config['MAIL_AVAILABLE'] = False
app.config['MAIL_ERROR'] = 'Email not configured. Messages will be saved locally.'

# If SMTP is available now, try to send any messages saved locally
def send_saved_messages():
    saved_path = os.path.join(os.path.dirname(__file__), 'saved_messages.txt')
    if not os.path.exists(saved_path):
        return
    try:
        with open(saved_path, 'r', encoding='utf-8') as f:
            content = f.read()

        entries = [e.strip() for e in content.split('---') if e.strip()]
        failures = []

        for entry in entries:
            try:
                msg = Message(
                    subject="Saved Contact Message",
                    sender=app.config.get('MAIL_USERNAME'),
                    recipients=[app.config.get('MAIL_USERNAME')]
                )
                msg.body = entry + "\n"
                mail.send(msg)
            except Exception as e:
                print('Failed to send saved message:', repr(e))
                failures.append(entry)

        if failures:
            # rewrite file with remaining failures
            with open(saved_path, 'w', encoding='utf-8') as f:
                for e in failures:
                    f.write('---\n')
                    f.write(e.strip() + '\n\n')
        else:
            os.remove(saved_path)

    except Exception as e:
        print('Error processing saved messages:', repr(e))


if app.config.get('MAIL_AVAILABLE'):
    send_saved_messages()

# ------------ DATABASE FUNCTIONS ------------
def validate_user(username, password):
    conn = sqlite3.connect('users.db')
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM users WHERE username = ? AND password = ?', (username, password))
    user = cursor.fetchone()
    conn.close()
    return user

def register_user(username, password):
    try:
        conn = sqlite3.connect('users.db')
        cursor = conn.cursor()
        cursor.execute('INSERT INTO users (username, password) VALUES (?, ?)', (username, password))
        conn.commit()
        conn.close()
        return True
    except sqlite3.IntegrityError:
        return False


# ------------ ROUTES ------------
@app.route('/')
def root():
    if 'username' not in session:
        return redirect(url_for('login'))
    return redirect(url_for('weather'))


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password'].strip()

        if validate_user(username, password):
            session['username'] = username
            return redirect(url_for('home'))
        else:
            return render_template('login.html', error="Invalid username or password")

    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username'].strip()
        password = request.form['password'].strip()

        if register_user(username, password):
            return redirect(url_for('login'))
        else:
            return render_template('register.html', error="Username already exists")

    return render_template('register.html')


@app.route('/logout')
def logout():
    session.pop('username', None)
    return render_template('logout.html')


@app.route('/home')
def home():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template('home.html')


@app.route('/about')
def about():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template('about.html')


# ------------ CONTACT PAGE WITH EMAIL ------------
@app.route('/contact', methods=['GET', 'POST'])
def contact():
    if 'username' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        message_text = request.form['message']

        # If SMTP is not available (bad credentials or unreachable), save message locally and inform user
        if not app.config.get('MAIL_AVAILABLE', False):
            # Save to a local file so messages are not lost when SMTP is misconfigured
            try:
                from datetime import datetime
                saved_path = os.path.join(os.path.dirname(__file__), 'saved_messages.txt')
                with open(saved_path, 'a', encoding='utf-8') as f:
                    f.write('---\n')
                    f.write(f'Time: {datetime.utcnow().isoformat()} UTC\n')
                    f.write(f'Name: {name}\nEmail: {email}\n')
                    f.write('Message:\n')
                    f.write(message_text + '\n')
                    f.write('\n')
                # Show a friendly success message when message is saved
                return render_template('contact.html', success=True, success_message="Your message has been saved and will be sent once email is configured.")
            except Exception as e:
                print('Failed to save message locally:', repr(e))
                return render_template('contact.html', error='Failed to save message. Please try again later.')

        # Attempt to send email when SMTP is available
        try:
            msg = Message(
                subject=f"New Contact Message from {name}",
                sender=app.config['MAIL_USERNAME'],
                recipients=[app.config['MAIL_USERNAME']]
            )

            msg.body = f"""
Name: {name}
Email: {email}

Message:
{message_text}
            """

            mail.send(msg)
            return render_template('contact.html', success=True)

        except smtplib.SMTPAuthenticationError:
            guidance = (
                "Authentication with the mail server failed. Check MAIL_USERNAME and MAIL_PASSWORD. "
                "If using Gmail, enable two-factor authentication and create an App Password, then set that App Password as MAIL_PASSWORD.")
            return render_template('contact.html', error=guidance)
        except Exception as e:
            print("Mail send error:", repr(e))
            return render_template('contact.html', error="Failed to send message. Please try again later.")

    # On GET, don't show error - just show the form cleanly
    return render_template('contact.html')


# ------------ WEATHER PAGE ------------
@app.route('/weather', methods=['GET', 'POST'])
def weather():
    if 'username' not in session:
        return redirect(url_for('login'))

    weather_data = None

    if request.method == 'POST':
        city = request.form['city'].strip()
        url = f"http://api.openweathermap.org/data/2.5/weather?q={city}&appid={API_KEY}&units=metric"

        try:
            response = requests.get(url)
            data = response.json()

            if data.get("cod") == 200:
                temp = data["main"]["temp"]
                desc = data["weather"][0]["description"].capitalize()

                # Simple Conditions
                if temp >= 35:
                    condition = "Hot"
                elif temp >= 25:
                    condition = "Warm"
                elif temp >= 15:
                    condition = "Cool"
                else:
                    condition = "Cold"

                weather_data = {
                    "city": data["name"],
                    "temp": temp,
                    "description": desc,
                    "condition": condition,
                    "humidity": data["main"]["humidity"],
                    "wind": data["wind"]["speed"]
                }
            else:
                weather_data = {"error": "City not found"}

        except Exception as e:
            weather_data = {"error": str(e)}

    return render_template('index.html', weather=weather_data)


# ------------ FORGOT PASSWORD (DUMMY) ------------
@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form['email']
        print(f"Password reset requested for: {email}")
        return render_template('forgot_password.html', message="Password reset link sent to your email.")
    return render_template('forgot_password.html')


# ------------ RUN APP ------------
if __name__ == '__main__':
    app.run(debug=True)
