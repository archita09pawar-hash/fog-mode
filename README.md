# Fog Mode — Connection Intelligence

Fog Mode is a railway connection-risk monitoring application. It records trip arrival estimates, calculates transfer buffers, classifies connection risk, and maintains observation history as estimates change.

The application currently supports manual and simulated estimates. It does not connect to a live train-data provider.

## Project Status

- Local backend and frontend implementation: verified.
- DynamoDB Local persistence and integration: verified.
- SAM template validation and local build: successful.
- SAM local API smoke tests: create (201), retrieve (200), update (201), and history (200) verified.
- Backend regression suite: 195 passed, 0 failed, 0 skipped.
- Frontend lint: 0 warnings and 0 errors.
- Frontend production build: successful.
- AWS deployment: not performed; the hackathon demo uses local SAM and DynamoDB Local.

## Features

- Create a connection assessment.
- Retrieve an existing trip using its trip ID.
- Submit updated arrival estimates.
- Recalculate connection risk.
- Display best-case and worst-case transfer buffers.
- Display estimate freshness and source.
- Retrieve chronological observation history.

## Architecture

Browser → React frontend → API → local HTTP adapter or API Gateway → Lambda handler → API dispatcher → trip service → DynamoDB repository → Amazon DynamoDB.

The backend uses a repository abstraction. The in-memory repository supports isolated tests; the DynamoDB repository provides persistence.

### Backend entry points

- Local server: `backend.local_server`
- Lambda handler: `backend.functions.lambda_handler.lambda_handler`

The local server converts HTTP requests into API Gateway HTTP API v2-compatible events and invokes the Lambda handler.

## Technology Stack

- Python 3.13
- boto3
- pytest
- Amazon DynamoDB
- DynamoDB Local
- Docker
- React 19
- Vite
- JavaScript
- Oxlint
- AWS SAM CLI

## Prerequisites

- Python 3.13 and pip
- Node.js and npm compatible with the installed Vite version
- Docker Desktop with Docker Engine running

## Backend Setup

From the repository root:

    py -3.13 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements-dev.txt
    python -m pip check

## DynamoDB Local Setup

Start the existing DynamoDB Local container:

    docker start fog-mode-dynamodb
    docker ps --filter "name=fog-mode-dynamodb"
    Test-NetConnection 127.0.0.1 -Port 8000

Local endpoint: `http://localhost:8000`

The current local container uses in-memory storage. Its data is not persistent across container restarts.

The application expects a DynamoDB table named `FogModeTrips` with partition key `PK` (String), sort key `SK` (String), and `PAY_PER_REQUEST` billing mode.

Do not recreate the table if it already exists.

## Backend Environment

Set these variables in the PowerShell session used to run the backend:

    $env:FOG_MODE_TABLE_NAME = "FogModeTrips"
    $env:AWS_REGION = "us-east-1"
    $env:FOG_MODE_DYNAMODB_ENDPOINT = "http://localhost:8000"
    $env:FOG_MODE_RUN_DYNAMODB_INTEGRATION = "1"

The DynamoDB endpoint override is for local development and testing. Do not configure it for the deployed Lambda environment.

## Run the Backend

From the repository root:

    python -m backend.local_server

The local API listens at `http://127.0.0.1:8001`.

Keep this terminal running while using the frontend.

## Frontend Setup

Open a separate PowerShell terminal:

    cd frontend
    npm ci
    npm run lint
    npm run build
    npm run dev

Vite serves the frontend at `http://127.0.0.1:5173/`.

The development proxy forwards `/api` requests to the local backend at port `8001`.

The Vite development proxy is not a production API-routing solution. Production frontend-to-backend routing must be configured before deployment.

## API Routes

| Method | Route | Purpose |
|---|---|---|
| POST | `/trips` | Create a trip |
| GET | `/trips/{tripId}` | Retrieve a trip |
| POST | `/trips/{tripId}/updates` | Submit an arrival estimate update |
| GET | `/trips/{tripId}/risk` | Retrieve the current risk assessment |
| GET | `/trips/{tripId}/history` | Retrieve observation history |

There is no `/health` route currently registered.

## Testing

Run the backend test suite from the repository root:

    python -m pytest backend\tests -v

For DynamoDB integration tests, ensure DynamoDB Local is running and configure the environment variables described above.

Run frontend checks from the `frontend` directory:

    npm run lint
    npm run build

## Verified Local Validation

Recorded local validation results:

- Backend: 195 passed, 0 failed, 0 skipped.
- DynamoDB integration: 8 passed.
- Python compilation: successful.
- Frontend lint: 0 warnings and 0 errors.
- Frontend production build: successful.
- npm audit: 0 vulnerabilities reported.

These results describe local validation, not a deployed AWS environment.

## AWS SAM Packaging and Local Build

The AWS SAM template is maintained in `infrastructure/template.yaml`.

Before building, prepare the Lambda source package from the committed backend source:

    python scripts/prepare_sam_package.py

Validate and build locally:

    sam validate --lint --template-file infrastructure/template.yaml
    sam build --template-file infrastructure/template.yaml

The packaging script creates `.aws-sam/fog-mode-package/`. This directory is generated and intentionally excluded from Git. Run the preparation script before the SAM build on a fresh checkout.

The local SAM API smoke tests were verified against DynamoDB Local. They are local container-based tests, not evidence of an AWS deployment.

## Optional Production Deployment Work

AWS deployment has not been performed. The current hackathon demonstration uses local SAM CLI and DynamoDB Local; production deployment is separate future work.

Remaining work:

1. Finalize production frontend API configuration and routing.
2. Review Lambda packaging and runtime compatibility.
3. Review least-privilege IAM policies and deployment parameters.
4. Review and finalize the existing SAM infrastructure configuration for production.
5. Configure production environment variables.
6. Deploy and verify backend API behavior.
7. Deploy the frontend and verify browser-to-API connectivity.
8. Perform end-to-end production smoke tests.

AWS resources must not be created until deployment configuration, region, cost implications and authorization are confirmed.

## Repository Structure

    fog-mode/
    ├── backend/
    │   ├── domain/
    │   ├── functions/
    │   ├── repositories/
    │   ├── services/
    │   ├── tests/
    │   ├── config.py
    │   └── local_server.py
    ├── frontend/
    │   ├── public/
    │   └── src/
    ├── requirements.txt
    ├── requirements-dev.txt
    └── README.md
