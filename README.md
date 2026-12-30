# BrightSmile Dental Clinic — Serverless Appointment Portal

A serverless dental clinic application for patient booking, dentist scheduling, secure medical-document sharing, and appointment reminders.

## Features

- Cognito authentication with separate Patient and Dentists group access
- Double-booking protection with MySQL uniqueness constraints
- Patient appointment booking, history, cancellation, and document access
- Dentist schedule management, status updates, clinical notes, and document uploads
- Private S3 document upload/download using five-minute presigned URLs
- SNS booking alerts and scheduled EventBridge reminders
- CloudWatch Lambda logs

## Project Structure

```text
frontend/                 Static patient, doctor, and clinic pages
lambdas/dental_api_handler.py
                          Main API Gateway Lambda
lambdas/upcoming_checker.py
                          Scheduled appointment reminder Lambda
layer/pymysql-layer.zip    Deployable AWS Lambda PyMySQL layer package
layer/python/             PyMySQL layer source
README.md
.gitignore
```

## AWS Architecture

```mermaid
flowchart LR
    Browser[Patient and Doctor Portals]
    Cognito[Amazon Cognito]
    API[API Gateway]
    Lambda[AWS Lambda - Dental API]
    Scheduler[EventBridge]
    Checker[AWS Lambda - Reminder Checker]
    RDS[(RDS MySQL)]
    S3[(Private S3 Bucket)]
    SNS[Amazon SNS]
    CW[Amazon CloudWatch]

    Browser --> Cognito
    Browser -->|JWT API requests| API
    API --> Lambda
    Lambda --> RDS
    Lambda --> S3
    Lambda --> SNS
    Scheduler --> Checker
    Checker --> RDS
    Checker --> SNS
    Lambda --> CW
    Checker --> CW
```

## API Routes

| Method | Route | Access | Purpose |
|---|---|---|---|
| GET | `/dentists` | Public or authenticated | List active dentists |
| POST | `/dentists` | Dentists group | Insert or synchronize dentist profile |
| GET | `/appointments` | Patient or dentist | List relevant appointments |
| GET | `/appointments?scope=slots&date=YYYY-MM-DD&dentist_id=ID` | Public or authenticated | Read booked slots |
| POST | `/appointments` | Patient | Create appointment |
| PATCH | `/appointments/{id}` | Owner or dentist | Cancel, update status, notes, or document key |
| POST | `/documents/presigned-url` | Authenticated | Generate an S3 upload URL |
| GET | `/appointments/{id}/document` | Owner or dentist | Generate an S3 document view URL |

## Required Lambda Environment Variables

### DentalAPIHandler

| Variable | Description |
|---|---|
| `DB_HOST` | RDS endpoint |
| `DB_USER` | Database user |
| `DB_PASS` | Database password |
| `DB_NAME` | Database name; defaults to `dental_clinic_db` |
| `S3_BUCKET` | Private document bucket |
| `SNS_TOPIC_ARN` | SNS topic ARN for appointment alerts |

### UpcomingAppointmentChecker

| Variable | Description |
|---|---|
| `DB_HOST` | RDS endpoint |
| `DB_USER` | Database user |
| `DB_PASS` | Database password |
| `DB_NAME` | Database name; defaults to `dental_clinic_db` |
| `SNS_TOPIC_ARN` | SNS reminder topic ARN |

## Frontend Configuration

Set these constants in `frontend/patient.html` and `frontend/doctor.html`:

```javascript
const COGNITO_REGION = "your-region";
const CLIENT_ID = "your-cognito-app-client-id";
const API_BASE = "https://your-api-gateway-stage";
```

The static HTML files can be hosted by Amazon S3 or any static web server.

## Database Tables

The application expects these MySQL tables:

- `Patients`
- `Dentists`
- `Appointments`

`Appointments` should include unique-booking protection for each dentist, date, and start time. Recommended reminder columns are `day_before_sent`, `morning_sent`, and `reminder_sent`.

## Local Syntax Check

```powershell
python -m compileall -q lambdas
```

## Security

- Store database credentials and SNS ARNs as Lambda environment variables or AWS Secrets Manager.
- Keep the S3 document bucket private and enable block public access.
- Restrict API authorization to Cognito JWTs.
- Subscribe trusted clinic recipients to the SNS topic.
- Do not commit deployment credentials or database passwords.
