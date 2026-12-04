import os
from dotenv import load_dotenv 
load_dotenv()
from flask import Flask, render_template, request, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash
import psycopg2
import uuid

app = Flask(__name__)
app.secret_key = "smartseat_secret_key_2026"



# Database Connection
def get_db_connection():
    database_url = os.getenv("DATABASE_URL")

    if database_url:
        # Render PostgreSQL connection
        conn = psycopg2.connect(database_url)
    else:
        # Local PostgreSQL connection
        conn = psycopg2.connect(
            host="localhost",
            database="smartseat_db",
            user="postgres",
            password=os.getenv("mounitest@123"),
            port="5432"
        )

    return conn



# Home Page
@app.route("/")
def home():
    return render_template("index.html")


# Signup
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        name = request.form["name"]
        email = request.form["email"]
        password = request.form["password"]

        hashed_password = generate_password_hash(password)

        conn = get_db_connection()
        cur = conn.cursor()

        try:
            cur.execute(
                """
                INSERT INTO users (name, email, password_hash)
                VALUES (%s, %s, %s)
                """,
                (name, email, hashed_password)
            )

            conn.commit()
            return "Signup successful! You can now login."

        except psycopg2.errors.UniqueViolation:
            conn.rollback()
            return "Email already registered. Please use another email."

        finally:
            cur.close()
            conn.close()

    return render_template("signup.html")


# Login
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        conn = get_db_connection()
        cur = conn.cursor()

        try:
            cur.execute(
                """
                SELECT id, name, password_hash
                FROM users
                WHERE email = %s
                """,
                (email,)
            )

            user = cur.fetchone()

            if user and check_password_hash(user[2], password):
                session["user_id"] = user[0]
                session["user_name"] = user[1]

                return redirect(url_for("events"))

            return "Invalid email or password. Please try again."

        finally:
            cur.close()
            conn.close()

    return render_template("login.html")


# Logout
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))
# Events Page
@app.route("/events")
def events():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT id, name, event_date, capacity
            FROM events
            ORDER BY id DESC
        """)

        events = cur.fetchall()

        return render_template(
            "events.html",
            events=events
        )

    finally:
        cur.close()
        conn.close()

# Seat Selection Page
@app.route("/seats/<int:event_id>")
def seats(event_id):
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # Get event details
        cur.execute("""
            SELECT id, name, event_date, capacity
            FROM events
            WHERE id = %s
        """, (event_id,))

        event = cur.fetchone()

        if event is None:
            return "Event not found."

        # Get already booked seats
        cur.execute("""
            SELECT seat_number
            FROM booking_seats
            WHERE event_id = %s
        """, (event_id,))

        booked_seats = [row[0] for row in cur.fetchall()]

        # Get seats currently held by users
        cur.execute("""
            SELECT seat_number
            FROM seat_holds
            WHERE event_id = %s
              AND expires_at > CURRENT_TIMESTAMP
        """, (event_id,))

        held_seats = [row[0] for row in cur.fetchall()]

        return render_template(
            "seats.html",
            event_id=event_id,
            event=event,
            capacity=event[3],
            booked_seats=booked_seats,
            held_seats=held_seats
        )

    finally:
        cur.close()
        conn.close()

# Hold Selected Seats for 2 Minutes
@app.route("/hold-seats/<int:event_id>", methods=["POST"])

# Hold Selected Seats for 2 Minutes
@app.route("/hold-seats/<int:event_id>", methods=["POST"])
def hold_seats(event_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    selected_seats = request.form.getlist("seats")

    if not selected_seats:
        return "Please select at least one seat."

    try:
        seat_numbers = [int(seat) for seat in selected_seats]

        if len(seat_numbers) != len(set(seat_numbers)):
            return "Duplicate seats are not allowed."

        if any(seat < 1 for seat in seat_numbers):
            return "Invalid seat number."

    except ValueError:
        return "Invalid seat selection."

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # Remove expired holds
        cur.execute("""
            DELETE FROM seat_holds
            WHERE expires_at <= CURRENT_TIMESTAMP
        """)

        # Get event capacity
        cur.execute("""
            SELECT capacity
            FROM events
            WHERE id = %s
        """, (event_id,))

        event = cur.fetchone()

        if event is None:
            conn.rollback()
            return "Event not found."

        capacity = event[0]

        if any(seat > capacity for seat in seat_numbers):
            conn.rollback()
            return f"Please select seats between 1 and {capacity}."

        # Check already booked seats
        cur.execute("""
            SELECT seat_number
            FROM booking_seats
            WHERE event_id = %s
              AND seat_number = ANY(%s)
        """, (event_id, seat_numbers))

        if cur.fetchall():
            conn.rollback()
            return "One or more seats are already booked."

        # Create 2-minute holds
        for seat in seat_numbers:
            cur.execute("""
                INSERT INTO seat_holds
                (user_id, event_id, seat_number, expires_at)
                VALUES (
                    %s, %s, %s,
                    CURRENT_TIMESTAMP + INTERVAL '2 minutes'
                )
            """, (session["user_id"], event_id, seat))

        conn.commit()

        return redirect(
            url_for("confirm_booking", event_id=event_id)
        )

    except psycopg2.errors.UniqueViolation:
        conn.rollback()
        return "One or more seats are already held. Please select other seats."

    except Exception as e:
        conn.rollback()
        return f"Something went wrong: {e}"

    finally:
        cur.close()
        conn.close()


# Confirm Booking
@app.route("/confirm-booking/<int:event_id>", methods=["GET", "POST"])
def confirm_booking(event_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    # Generate idempotency key
    if request.method == "GET":
        idempotency_key = str(uuid.uuid4())

        return render_template(
            "confirm.html",
            event_id=event_id,
            idempotency_key=idempotency_key
        )

    idempotency_key = request.form.get("idempotency_key")

    if not idempotency_key:
        return "Invalid booking request. Please try again."

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # Check previous booking with same request key
        cur.execute("""
            SELECT id FROM bookings
            WHERE user_id = %s
              AND idempotency_key = %s
        """, (session["user_id"], idempotency_key))

        existing = cur.fetchone()

        if existing:
            conn.rollback()
            return f"Booking already confirmed! Booking ID: {existing[0]}"

        # Lock active seat holds
        cur.execute("""
            SELECT seat_number
            FROM seat_holds
            WHERE user_id = %s
              AND event_id = %s
              AND expires_at > CURRENT_TIMESTAMP
            ORDER BY seat_number
            FOR UPDATE
        """, (session["user_id"], event_id))

        seats = [row[0] for row in cur.fetchall()]

        if not seats:
            conn.rollback()
            return "Your seat hold has expired. Please select seats again."

        # Create booking
        cur.execute("""
            INSERT INTO bookings
            (user_id, event_id, seats, booking_status, idempotency_key)
            VALUES (%s, %s, %s, 'confirmed', %s)
            RETURNING id
        """, (
            session["user_id"],
            event_id,
            len(seats),
            idempotency_key
        ))

        booking_id = cur.fetchone()[0]

        # Save individual booked seats
        for seat in seats:
            cur.execute("""
                INSERT INTO booking_seats
                (booking_id, event_id, seat_number)
                VALUES (%s, %s, %s)
            """, (booking_id, event_id, seat))

        # Delete only this user's holds for this event
        cur.execute("""
            DELETE FROM seat_holds
            WHERE user_id = %s
              AND event_id = %s
        """, (session["user_id"], event_id))

        conn.commit()

        return (
            "Booking confirmed successfully! "
            f"Booking ID: {booking_id}"
        )

    except psycopg2.errors.UniqueViolation:
        conn.rollback()

        # Check whether the same request was already confirmed
        cur.execute("""
            SELECT id FROM bookings
            WHERE user_id = %s
              AND idempotency_key = %s
        """, (session["user_id"], idempotency_key))

        existing = cur.fetchone()

        if existing:
            return f"Booking already confirmed! Booking ID: {existing[0]}"

        return "One or more seats are already booked or held."

    except Exception as e:
        conn.rollback()
        return f"Booking failed: {e}"

    finally:
        cur.close()
        conn.close()

# Create Event
@app.route("/create-event", methods=["GET", "POST"])
def create_event():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        event_name = request.form["event_name"]
        event_date = request.form["event_date"]
        capacity = request.form["capacity"]

        try:
            capacity = int(capacity)

            if capacity <= 0:
                return "Capacity must be greater than zero."

            conn = get_db_connection()
            cur = conn.cursor()

            cur.execute("""
                INSERT INTO events
                (name, event_date, capacity, organiser_id)
                VALUES (%s, %s, %s, %s)
            """, (
                event_name,
                event_date,
                capacity,
                session["user_id"]
            ))

            conn.commit()

            return "Event created successfully!"

        except Exception as e:
            if 'conn' in locals():
                conn.rollback()
            return f"Event creation failed: {e}"

        finally:
            if 'cur' in locals():
                cur.close()
            if 'conn' in locals():
                conn.close()

    return render_template("create_event.html")
# My Bookings
@app.route("/my-bookings")
def my_bookings():
    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            SELECT
                b.id,
                e.name,
                e.event_date,
                b.seats,
                b.booking_status,
                COALESCE(
                    STRING_AGG(
                        bs.seat_number::text,
                        ', ' ORDER BY bs.seat_number
                    ),
                    'Not available'
                )
            FROM bookings b
            JOIN events e ON b.event_id = e.id
            LEFT JOIN booking_seats bs
                ON b.id = bs.booking_id
            WHERE b.user_id = %s
            GROUP BY
                b.id, e.name, e.event_date,
                b.seats, b.booking_status
            ORDER BY b.id DESC
        """, (session["user_id"],))

        bookings = cur.fetchall()

        return render_template(
            "my_bookings.html",
            bookings=bookings
        )

    finally:
        cur.close()
        conn.close()

# Cancel Booking
@app.route("/cancel-booking/<int:booking_id>", methods=["POST"])
def cancel_booking(booking_id):

    if "user_id" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()
    cur = conn.cursor()

    try:
        # Check booking ownership and lock the booking
        cur.execute("""
            SELECT id, booking_status
            FROM bookings
            WHERE id = %s AND user_id = %s
            FOR UPDATE
        """, (booking_id, session["user_id"]))

        booking = cur.fetchone()

        if booking is None:
            conn.rollback()
            return "Booking not found."

        if booking[1] != "confirmed":
            conn.rollback()
            return "This booking is already cancelled."

        # Release booked seats
        cur.execute("""
            DELETE FROM booking_seats
            WHERE booking_id = %s
        """, (booking_id,))

        # Update booking status
        cur.execute("""
            UPDATE bookings
            SET booking_status = 'cancelled'
            WHERE id = %s
        """, (booking_id,))

        conn.commit()

        return redirect(url_for("my_bookings"))

    except Exception as e:
        conn.rollback()
        return f"Cancellation failed: {e}"

    finally:
        cur.close()
        conn.close()
# Database Test
@app.route("/db-test")
def db_test():
    try:
        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute("SELECT 1")

        cur.close()
        conn.close()

        return "Database connected successfully!"

    except Exception as e:
        return f"Database connection failed: {e}"


# Run Flask Application
if __name__ == "__main__":
    app.run(debug=True)