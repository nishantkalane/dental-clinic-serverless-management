import datetime
import json
import logging
import os
import boto3
import pymysql

logger = logging.getLogger()
logger.setLevel(logging.INFO)

s3 = boto3.client("s3")
sns = boto3.client("sns")

DB_HOST = os.environ["DB_HOST"].strip()
DB_USER = os.environ["DB_USER"].strip()
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ.get("DB_NAME", "dental_clinic_db").strip()
S3_BUCKET = os.environ.get("S3_BUCKET", "dental-patient-docs-project24").strip()
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()

ALLOWED_FOLDERS = {"xrays", "consent-forms", "prescriptions"}
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_STATUSES = {"BOOKED", "CONFIRMED", "COMPLETED", "NO_SHOW", "CANCELLED"}


def get_db():
    return pymysql.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASS,
        database=DB_NAME,
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        connect_timeout=8,
    )


def json_default(obj):
    if isinstance(obj, (datetime.date, datetime.datetime)):
        return obj.isoformat()
    if isinstance(obj, datetime.timedelta):
        total_seconds = int(obj.total_seconds())
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return str(obj)


def time_ranges_overlap(start_a, end_a, start_b, end_b):
    start_a = str(start_a)[:5]
    end_a = str(end_a)[:5]
    start_b = str(start_b)[:5]
    end_b = str(end_b)[:5]
    return start_a < end_b and end_a > start_b


def response(status_code, payload):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization",
        },
        "body": json.dumps(payload, default=json_default),
    }


def get_user_context(event):
    rc = event.get("requestContext") or {}
    authorizer = rc.get("authorizer") or {}
    jwt_claims = (authorizer.get("jwt") or {}).get("claims") or authorizer.get("claims") or {}

    sub = jwt_claims.get("sub", "")
    email = jwt_claims.get("email", "")
    name = jwt_claims.get("name") or (email.split("@")[0] if email else "Clinic User")
    raw_groups = jwt_claims.get("cognito:groups", [])
    if isinstance(raw_groups, str):
        groups = [g.strip("[] ") for g in raw_groups.split(",") if g.strip("[] ")]
    else:
        groups = list(raw_groups)

    return {"sub": sub, "email": email, "name": name, "groups": groups, "is_dentist": "Dentists" in groups}


def send_sns_alert(subject, message):
    if not SNS_TOPIC_ARN:
        return
    try:
        sns.publish(TopicArn=SNS_TOPIC_ARN, Subject=subject[:100], Message=message)
    except Exception as exc:
        logger.warning(f"SNS_PUBLISH_WARN | error={str(exc)}")


def ensure_patient_record(conn, user, phone="Not Provided", dob=None):
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM Patients WHERE cognito_sub = %s OR email = %s LIMIT 1", (user["sub"], user["email"]))
        row = cur.fetchone()
        if row:
            if not row.get("cognito_sub") and user["sub"]:
                cur.execute("UPDATE Patients SET cognito_sub = %s WHERE patient_id = %s", (user["sub"], row["patient_id"]))
            if phone and phone != "Not Provided" and row.get("phone") == "Not Provided":
                cur.execute("UPDATE Patients SET phone = %s WHERE patient_id = %s", (phone, row["patient_id"]))
            return row

        cur.execute(
            "INSERT INTO Patients (cognito_sub, full_name, email, phone, date_of_birth) VALUES (%s, %s, %s, %s, %s)",
            (user["sub"] or None, user["name"], user["email"], phone, dob or None),
        )
        cur.execute("SELECT * FROM Patients WHERE patient_id = %s", (cur.lastrowid,))
        return cur.fetchone()


def lambda_handler(event, context):
    http_info = (event.get("requestContext") or {}).get("http") or {}
    method = (http_info.get("method") or event.get("httpMethod") or "").upper()
    path = http_info.get("path") or event.get("path") or ""
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}

    logger.info(f"API_REQUEST | method={method} | path={path}")

    if method == "OPTIONS":
        return response(200, {"message": "OK"})

    user = get_user_context(event)

    try:
        conn = get_db()
        try:
            # 1. LIST ACTIVE DENTISTS (GET /dentists)
            if method == "GET" and path.endswith("/dentists"):
                with conn.cursor() as cur:
                    cur.execute("SELECT dentist_id, full_name, email, specialty, chair_number FROM Dentists WHERE is_active = TRUE ORDER BY dentist_id")
                    dentists = cur.fetchall()
                return response(200, {"dentists": dentists})

            # 1A. SYNC AUTHENTICATED DENTIST PROFILE (POST /dentists)
            if method == "POST" and path.endswith("/dentists"):
                if not user["is_dentist"]:
                    return response(403, {"message": "Only users in the Dentists Cognito group can sync a dentist profile."})

                body = json.loads(event.get("body") or "{}")
                full_name = (body.get("full_name") or user["name"]).strip()
                email = (body.get("email") or user["email"]).strip()
                specialty = (body.get("specialty") or "General & Preventive Dentistry").strip()
                chair_number = (body.get("chair_number") or "Chair 1").strip()
                if not email:
                    return response(400, {"message": "Dentist email is required."})

                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO Dentists (cognito_sub, full_name, email, specialty, chair_number, is_active)
                        VALUES (%s, %s, %s, %s, %s, TRUE)
                        ON DUPLICATE KEY UPDATE
                            cognito_sub = VALUES(cognito_sub),
                            full_name = VALUES(full_name),
                            specialty = VALUES(specialty),
                            chair_number = VALUES(chair_number),
                            is_active = TRUE
                        """,
                        (user["sub"] or None, full_name, email, specialty, chair_number),
                    )
                    cur.execute(
                        "SELECT dentist_id, full_name, email, specialty, chair_number FROM Dentists WHERE email = %s",
                        (email,),
                    )
                    dentist = cur.fetchone()
                return response(200, {"message": "Dentist profile synchronized.", "dentist": dentist})

            # 2. VIEW APPOINTMENTS (GET /appointments)
            if method == "GET" and path.endswith("/appointments"):
                date_filter = (query_params.get("date") or "").strip()
                dentist_id = (query_params.get("dentist_id") or "").strip()
                scope = (query_params.get("scope") or "").strip()

                with conn.cursor() as cur:
                    # Public/patient slot availability check for a specific date
                    if scope == "slots" and date_filter:
                        sql = "SELECT dentist_id, appointment_date, start_time, end_time, status FROM Appointments WHERE appointment_date = %s AND status != 'CANCELLED'"
                        params = [date_filter]
                        if dentist_id:
                            sql += " AND dentist_id = %s"
                            params.append(dentist_id)
                        cur.execute(sql, tuple(params))
                        return response(200, {"bookedSlots": cur.fetchall()})

                    # Dentist portal: view clinic schedule
                    if user["is_dentist"]:
                        sql = """
                            SELECT a.*, p.full_name AS patient_name, p.email AS patient_email, p.phone AS patient_phone,
                                   d.full_name AS dentist_name, d.specialty, d.chair_number
                            FROM Appointments a
                            JOIN Patients p ON a.patient_id = p.patient_id
                            JOIN Dentists d ON a.dentist_id = d.dentist_id
                            WHERE 1=1
                        """
                        params = []
                        if date_filter:
                            sql += " AND a.appointment_date = %s"
                            params.append(date_filter)
                        if dentist_id:
                            sql += " AND a.dentist_id = %s"
                            params.append(dentist_id)
                        sql += " ORDER BY a.appointment_date ASC, a.start_time ASC"
                        cur.execute(sql, tuple(params))
                        return response(200, {"role": "Dentist", "appointments": cur.fetchall()})

                    # Patient portal: ensure patient row exists and return only their appointments
                    patient = ensure_patient_record(conn, user)
                    cur.execute(
                        """
                        SELECT a.*, d.full_name AS dentist_name, d.specialty, d.chair_number
                        FROM Appointments a
                        JOIN Dentists d ON a.dentist_id = d.dentist_id
                        WHERE a.patient_id = %s
                        ORDER BY a.appointment_date DESC, a.start_time DESC
                        """,
                        (patient["patient_id"],),
                    )
                    return response(200, {"role": "Patient", "patient": patient, "appointments": cur.fetchall()})

            # 2A. PUBLIC SLOT AVAILABILITY (GET /slots)
            if method == "GET" and path.endswith("/slots"):
                date_filter = (query_params.get("date") or "").strip()
                dentist_id = (query_params.get("dentist_id") or "").strip()
                if not date_filter or not dentist_id:
                    return response(400, {"message": "date and dentist_id are required."})

                try:
                    datetime.datetime.strptime(date_filter, "%Y-%m-%d")
                    dentist_id_int = int(dentist_id)
                except (ValueError, TypeError):
                    return response(400, {"message": "Invalid date or dentist_id."})

                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT appointment_id, appointment_date, start_time, end_time, status
                        FROM Appointments
                        WHERE dentist_id = %s
                          AND appointment_date = %s
                          AND status NOT IN ('CANCELLED', 'NO_SHOW')
                        ORDER BY start_time ASC
                        """,
                        (dentist_id_int, date_filter),
                    )
                    appointments = cur.fetchall()
                return response(200, {
                    "dentist_id": dentist_id_int,
                    "appointment_date": date_filter,
                    "booked_ranges": appointments,
                    "appointments": appointments,
                })

            # 3. BOOK APPOINTMENT (POST /appointments)
            if method == "POST" and path.endswith("/appointments"):
                body = json.loads(event.get("body") or "{}")
                phone = (body.get("phone") or "Not Provided").strip()
                dob = (body.get("date_of_birth") or "").strip() or None
                patient = ensure_patient_record(conn, user, phone=phone, dob=dob)

                try:
                    dentist_id = int(body["dentist_id"])
                except (KeyError, TypeError, ValueError):
                    return response(400, {"message": "A valid dentist_id is required."})
                appt_date = body["appointment_date"].strip()
                start_time = body["start_time"].strip()
                end_time = body.get("end_time", "").strip()
                try:
                    duration_minutes = int(body.get("duration_minutes") or 30)
                except (TypeError, ValueError):
                    return response(400, {"message": "duration_minutes must be a number."})
                if duration_minutes < 30 or duration_minutes > 180:
                    return response(400, {"message": "duration_minutes must be between 30 and 180."})
                if not end_time:
                    dt_start = datetime.datetime.strptime(start_time[:5], "%H:%M")
                    end_time = (dt_start + datetime.timedelta(minutes=duration_minutes)).strftime("%H:%M:%S")
                try:
                    dt_start = datetime.datetime.strptime(start_time[:5], "%H:%M")
                    dt_end = datetime.datetime.strptime(end_time[:5], "%H:%M")
                    datetime.datetime.strptime(appt_date, "%Y-%m-%d")
                except ValueError:
                    return response(400, {"message": "appointment_date, start_time, and end_time must use valid formats."})
                if dt_end <= dt_start:
                    return response(400, {"message": "end_time must be after start_time."})

                treatment_type = body["treatment_type"].strip()
                notes = (body.get("notes") or "").strip()
                doc_key = (body.get("document_s3_key") or "").strip() or None

                with conn.cursor() as cur:
                    cur.execute("SELECT full_name, chair_number FROM Dentists WHERE dentist_id = %s", (dentist_id,))
                    dentist = cur.fetchone()
                    if not dentist:
                        return response(404, {"message": "Selected dentist not found."})

                    try:
                        cur.execute(
                            """
                            SELECT appointment_id
                            FROM Appointments
                            WHERE dentist_id = %s
                              AND appointment_date = %s
                              AND status NOT IN ('CANCELLED', 'NO_SHOW')
                              AND start_time < %s
                              AND end_time > %s
                            LIMIT 1
                            """,
                            (dentist_id, appt_date, end_time, start_time),
                        )
                        if cur.fetchone():
                            return response(409, {"message": "That appointment overlaps an existing booking. Please pick another slot."})

                        cur.execute(
                            """
                            SELECT appointment_id
                            FROM Appointments
                            WHERE dentist_id = %s
                              AND appointment_date = %s
                              AND start_time = %s
                              AND status = 'CANCELLED'
                            LIMIT 1
                            """,
                            (dentist_id, appt_date, start_time),
                        )
                        cancelled = cur.fetchone()
                        if cancelled:
                            appt_id = cancelled["appointment_id"]
                            cur.execute(
                                """
                                UPDATE Appointments
                                SET patient_id = %s, end_time = %s, treatment_type = %s, notes = %s,
                                    document_s3_key = %s, status = 'BOOKED',
                                    day_before_sent = FALSE, morning_sent = FALSE, reminder_sent = FALSE
                                WHERE appointment_id = %s
                                """,
                                (patient["patient_id"], end_time, treatment_type, notes, doc_key, appt_id),
                            )
                        else:
                            cur.execute(
                                """
                                INSERT INTO Appointments
                                (patient_id, dentist_id, appointment_date, start_time, end_time, treatment_type, notes, document_s3_key)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                                """,
                                (patient["patient_id"], dentist_id, appt_date, start_time, end_time, treatment_type, notes, doc_key),
                            )
                            appt_id = cur.lastrowid
                    except pymysql.err.IntegrityError as ie:
                        if ie.args[0] == 1062:
                            return response(409, {"message": "That time slot is already booked for this dentist. Please pick another slot."})
                        raise

                send_sns_alert(
                    f"Dental Appointment Booked (#{appt_id})",
                    (
                        f"New Dental Appointment Confirmed!\n"
                        f"Appointment ID: #{appt_id}\n"
                        f"Patient: {patient['full_name']} ({patient['email']})\n"
                        f"Dentist: {dentist['full_name']} ({dentist['chair_number']})\n"
                        f"Date & Time: {appt_date} at {start_time}\n"
                        f"Treatment: {treatment_type}\n"
                    ),
                )
                logger.info(f"APPT_BOOKED | appointment_id={appt_id} | patient_id={patient['patient_id']}")
                return response(201, {"message": "Appointment booked successfully!", "appointment_id": appt_id})

            # 4. UPDATE APPOINTMENT STATUS / NOTES / DOCUMENT (PATCH /appointments/{id})
            if method == "PATCH" and "/appointments/" in path:
                appt_id = int(path_params.get("id") or path.rstrip("/").split("/")[-1])
                body = json.loads(event.get("body") or "{}")
                updates = []
                params = []

                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT patient_id, status FROM Appointments WHERE appointment_id = %s",
                        (appt_id,),
                    )
                    appointment = cur.fetchone()
                if not appointment:
                    return response(404, {"message": "Appointment not found."})

                if "status" in body:
                    new_status = body["status"].strip().upper()
                    if new_status not in ALLOWED_STATUSES:
                        return response(400, {"message": f"Status must be one of: {', '.join(sorted(ALLOWED_STATUSES))}"})
                    if not user["is_dentist"] and new_status != "CANCELLED":
                        return response(403, {"message": "Patients can only cancel their own appointments."})
                    if not user["is_dentist"]:
                        patient = ensure_patient_record(conn, user)
                        if appointment["patient_id"] != patient["patient_id"]:
                            return response(403, {"message": "You can only cancel your own appointments."})
                    updates.append("status = %s")
                    params.append(new_status)

                if "notes" in body:
                    if not user["is_dentist"]:
                        return response(403, {"message": "Only dentists can update clinical notes."})
                    updates.append("notes = %s")
                    params.append(body["notes"].strip())

                if "document_s3_key" in body:
                    if not user["is_dentist"]:
                        return response(403, {"message": "Only dentists can attach post-visit documents."})
                    updates.append("document_s3_key = %s")
                    params.append(body["document_s3_key"].strip())

                if not updates:
                    return response(400, {"message": "No valid fields provided to update."})

                params.append(appt_id)
                with conn.cursor() as cur:
                    cur.execute(f"UPDATE Appointments SET {', '.join(updates)} WHERE appointment_id = %s", tuple(params))

                if "status" in body:
                    send_sns_alert(
                        f"Dental Appointment #{appt_id} — {body['status'].upper()}",
                        f"Appointment #{appt_id} status was updated to {body['status'].upper()} by {user['email']}.",
                    )
                return response(200, {"message": f"Appointment #{appt_id} updated."})

            # 5. GENERATE S3 PRESIGNED UPLOAD URL (POST /documents/presigned-url)
            if method == "POST" and path.endswith("/documents/presigned-url"):
                body = json.loads(event.get("body") or "{}")
                folder = (body.get("folder") or "xrays").strip().lower()
                file_name = os.path.basename((body.get("fileName") or "").strip())
                content_type = (body.get("contentType") or "application/octet-stream").strip()

                if folder not in ALLOWED_FOLDERS:
                    return response(400, {"message": f"Folder must be one of: {', '.join(sorted(ALLOWED_FOLDERS))}"})
                _, ext = os.path.splitext(file_name.lower())
                if ext not in ALLOWED_EXTENSIONS:
                    return response(400, {"message": "Allowed formats: PDF, PNG, JPG, JPEG, WEBP."})

                ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S")
                s3_key = f"{folder}/{ts}_{file_name}"
                upload_url = s3.generate_presigned_url(
                    "put_object",
                    Params={"Bucket": S3_BUCKET, "Key": s3_key, "ContentType": content_type},
                    ExpiresIn=300,
                )
                return response(200, {"uploadUrl": upload_url, "s3Key": s3_key})

            # 6. GENERATE S3 PRESIGNED DOWNLOAD/VIEW URL (GET /appointments/{id}/document)
            if method == "GET" and path.endswith("/document"):
                appt_id = int(path_params.get("id") or path.rstrip("/").split("/")[-2])
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT appointment_id, patient_id, document_s3_key FROM Appointments WHERE appointment_id = %s",
                        (appt_id,),
                    )
                    appt = cur.fetchone()
                if not appt or not appt.get("document_s3_key"):
                    return response(404, {"message": "No dental document attached to this appointment."})
                if not user["is_dentist"]:
                    patient = ensure_patient_record(conn, user)
                    if appt["patient_id"] != patient["patient_id"]:
                        return response(403, {"message": "You can only view documents attached to your own appointments."})

                view_url = s3.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": S3_BUCKET, "Key": appt["document_s3_key"]},
                    ExpiresIn=300,
                )
                return response(200, {"s3Key": appt["document_s3_key"], "viewUrl": view_url})

            return response(404, {"message": f"Route not found: {method} {path}"})
        finally:
            conn.close()
    except KeyError as ke:
        return response(400, {"message": f"Missing required field: {str(ke)}"})
    except Exception as exc:
        logger.error(f"SERVER_ERROR | error={str(exc)}")
        return response(500, {"message": "Internal server error", "error": str(exc)})