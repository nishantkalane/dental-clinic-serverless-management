import datetime
import json
import logging
import os
from zoneinfo import ZoneInfo
import boto3
import pymysql

logger = logging.getLogger()
logger.setLevel(logging.INFO)

sns = boto3.client("sns")
IST = ZoneInfo("Asia/Kolkata")

DB_HOST = os.environ["DB_HOST"].strip()
DB_USER = os.environ["DB_USER"].strip()
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ.get("DB_NAME", "dental_clinic_db").strip()
SNS_TOPIC_ARN = os.environ["SNS_TOPIC_ARN"].strip()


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


def format_time(val):
    if isinstance(val, datetime.timedelta):
        total = int(val.total_seconds())
        h, rem = divmod(total, 3600)
        m, _ = divmod(rem, 60)
        return f"{h:02d}:{m:02d}"
    return str(val)[:5]


def publish_email(subject, body):
    sns.publish(TopicArn=SNS_TOPIC_ARN, Subject=subject[:100], Message=body)


def lambda_handler(event, context):
    mode = (event.get("mode") or "THIRTY_MIN_DOCTOR").strip().upper()
    now_ist = datetime.datetime.now(IST)
    today_str = now_ist.strftime("%Y-%m-%d")
    tomorrow_str = (now_ist + datetime.timedelta(days=1)).strftime("%Y-%m-%d")

    logger.info(f"CHECKER_START | mode={mode} | now_ist={now_ist.isoformat()}")

    conn = get_db()
    sent_count = 0

    try:
        with conn.cursor() as cur:
            # 1. DAY BEFORE REMINDER (Sent evening before appointment)
            if mode == "DAY_BEFORE":
                cur.execute(
                    """
                    SELECT a.appointment_id, a.appointment_date, a.start_time, a.treatment_type,
                           p.full_name AS patient_name, p.email AS patient_email,
                           d.full_name AS dentist_name, d.chair_number
                    FROM Appointments a
                    JOIN Patients p ON a.patient_id = p.patient_id
                    JOIN Dentists d ON a.dentist_id = d.dentist_id
                    WHERE a.appointment_date = %s
                      AND a.status IN ('BOOKED', 'CONFIRMED')
                      AND a.day_before_sent = FALSE
                    ORDER BY a.start_time ASC
                    """,
                    (tomorrow_str,),
                )
                rows = cur.fetchall()
                for r in rows:
                    t_str = format_time(r["start_time"])
                    publish_email(
                        f"Dental Reminder: Appointment Tomorrow at {t_str}",
                        (
                            f"Hello {r['patient_name']},\n\n"
                            f"Friendly reminder of your dental appointment tomorrow ({tomorrow_str}):\n"
                            f"• Time: {t_str} IST\n"
                            f"• Dentist: {r['dentist_name']} ({r['chair_number']})\n"
                            f"• Treatment: {r['treatment_type']}\n\n"
                            f"Please arrive 10 minutes early and upload any prior X-rays in the Patient Portal."
                        ),
                    )
                    cur.execute("UPDATE Appointments SET day_before_sent = TRUE WHERE appointment_id = %s", (r["appointment_id"],))
                    sent_count += 1

            # 2. MORNING DIGEST (Same-day morning alert for Patients + Full lineup for Dentists)
            elif mode == "MORNING_DIGEST":
                cur.execute(
                    """
                    SELECT a.appointment_id, a.appointment_date, a.start_time, a.treatment_type,
                           p.full_name AS patient_name, p.email AS patient_email, p.phone AS patient_phone,
                           d.full_name AS dentist_name, d.chair_number
                    FROM Appointments a
                    JOIN Patients p ON a.patient_id = p.patient_id
                    JOIN Dentists d ON a.dentist_id = d.dentist_id
                    WHERE a.appointment_date = %s
                      AND a.status IN ('BOOKED', 'CONFIRMED')
                      AND a.morning_sent = FALSE
                    ORDER BY d.dentist_id ASC, a.start_time ASC
                    """,
                    (today_str,),
                )
                rows = cur.fetchall()
                if rows:
                    schedule_lines = []
                    for r in rows:
                        t_str = format_time(r["start_time"])
                        publish_email(
                            f"Today's Dental Appointment at {t_str} IST",
                            (
                                f"Good morning {r['patient_name']},\n\n"
                                f"Your dental visit is scheduled for today ({today_str}) at {t_str} IST "
                                f"with {r['dentist_name']} ({r['chair_number']}) for {r['treatment_type']}."
                            ),
                        )
                        schedule_lines.append(
                            f"• {t_str} | {r['dentist_name']} ({r['chair_number']}) | Patient: {r['patient_name']} ({r['patient_phone']}) | {r['treatment_type']}"
                        )
                        cur.execute("UPDATE Appointments SET morning_sent = TRUE WHERE appointment_id = %s", (r["appointment_id"],))
                        sent_count += 1

                    publish_email(
                        f"Dentist Morning Schedule ({today_str}) — {len(rows)} Visit(s)",
                        "Good morning Doctors,\n\nToday's confirmed dental clinic schedule:\n\n" + "\n".join(schedule_lines),
                    )

            # 3. 30-MINUTE PRE-APPOINTMENT DOCTOR CHECKER (Triggered every 5 minutes)
            else:
                cur.execute(
                    """
                    SELECT a.appointment_id, a.appointment_date, a.start_time, a.treatment_type,
                           p.full_name AS patient_name, p.phone AS patient_phone,
                           d.full_name AS dentist_name, d.chair_number
                    FROM Appointments a
                    JOIN Patients p ON a.patient_id = p.patient_id
                    JOIN Dentists d ON a.dentist_id = d.dentist_id
                    WHERE a.appointment_date = %s
                      AND a.status IN ('BOOKED', 'CONFIRMED')
                      AND a.reminder_sent = FALSE
                    """,
                    (today_str,),
                )
                rows = cur.fetchall()
                for r in rows:
                    t_str = format_time(r["start_time"])
                    hour, minute = map(int, t_str.split(":"))
                    appt_dt = now_ist.replace(hour=hour, minute=minute, second=0, microsecond=0)
                    mins_until = (appt_dt - now_ist).total_seconds() / 60.0

                    # Trigger when appointment is within the next 35 minutes (and not already >10 mins past)
                    if -10 <= mins_until <= 35:
                        publish_email(
                            f"30-Min Doctor Alert: {r['patient_name']} at {t_str} ({r['chair_number']})",
                            (
                                f"Upcoming Dental Appointment in ~{max(0, int(round(mins_until)))} minute(s):\n"
                                f"• Dentist: {r['dentist_name']} ({r['chair_number']})\n"
                                f"• Patient: {r['patient_name']} ({r['patient_phone']})\n"
                                f"• Time: {t_str} IST\n"
                                f"• Treatment: {r['treatment_type']}"
                            ),
                        )
                        cur.execute("UPDATE Appointments SET reminder_sent = TRUE WHERE appointment_id = %s", (r["appointment_id"],))
                        sent_count += 1

        logger.info(f"CHECKER_DONE | mode={mode} | reminders_sent={sent_count}")
        return {"statusCode": 200, "body": json.dumps({"mode": mode, "remindersSent": sent_count})}
    finally:
        conn.close()