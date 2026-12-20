# Blanket Run ❄️

### An AWS-Powered Humanitarian Logistics and Winter-Relief Platform

**Connecting donors, collection centres, shelters and volunteers through a coordinated winter-relief distribution system.**

[![AWS](https://img.shields.io/badge/Cloud-AWS-orange?logo=amazonaws)](https://aws.amazon.com/)
[![React](https://img.shields.io/badge/Frontend-React-61DAFB?logo=react)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/Language-TypeScript-3178C6?logo=typescript)](https://www.typescriptlang.org/)
[![Python](https://img.shields.io/badge/Backend-Python-3776AB?logo=python)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-AWS%20Lambda-orange)](https://aws.amazon.com/lambda/)
[![AWS](https://img.shields.io/badge/Deployment-AWS%20Amplify-orange?logo=awsamplify)](https://aws.amazon.com/amplify/)

**Live Application:** https://blanket-run-frontend-bxbnnf.amplify.app

**GitHub Repository:** https://github.com/Chakridhar9/blanket-run

---

## 1. About the Project

Blanket Run is a humanitarian logistics platform designed to improve how winter-relief donations are collected, managed, allocated and delivered to people who need them.

During winter-relief campaigns, donated blankets and warm clothing often pass through multiple collection points and distribution teams. Without a coordinated system, it becomes difficult to maintain accurate inventory, identify urgent requirements, prevent allocation conflicts and track deliveries.

Blanket Run addresses these challenges by bringing the complete relief distribution workflow into one platform.

It connects donors, individuals and families requesting assistance, collection-centre managers, volunteers and administrators through dedicated role-based portals.

The platform uses AWS serverless infrastructure to support authentication, inventory management, shelter requirements, intelligent matching, allocation management and delivery tracking.

---

## 2. Problem Statement

Winter-relief initiatives involve several people and organisations working together to distribute essential supplies.

However, these operations can face challenges such as:

- Difficulty coordinating donations across multiple collection centres.
- Limited visibility into available blanket inventory.
- Challenges identifying and prioritising shelter requirements.
- Manual coordination between collection centres and delivery volunteers.
- Duplicate or conflicting inventory allocations.
- Limited visibility into delivery progress.
- Difficulty maintaining a reliable record of operational activities.

These issues can affect the speed, transparency and efficiency of humanitarian distribution.

## 3. Our Solution

Blanket Run provides a centralised platform for managing the winter-relief distribution process.

The system coordinates donations, physical inventory intake, shelter requirements, inventory matching, allocation and volunteer delivery.

Each participant receives an interface designed around their responsibilities.

Instead of managing these activities independently, the platform connects them through a shared backend and coordinated workflows.

---

## 4. Key Features

### Five Role-Based Portals

**1. Donor Portal**

Allows donors to participate in winter-relief initiatives.

- Submit blanket and winter-clothing donations.
- Browse registered collection centres.
- View personal donation records.
- Track donation-related activity.

**2. Requester Portal**

Allows individuals, families and shelters to request winter-relief assistance.

- Submit blanket requirements.
- Specify quantity and urgency.
- Select requirement categories.
- View personal request history.
- Track allocation and delivery progress.

**3. Volunteer Portal**

Coordinates volunteers responsible for delivering allocated relief supplies.

- View available delivery tasks.
- Claim and unclaim eligible tasks.
- Confirm collection and pickup.
- Upload delivery proof.
- Confirm successful delivery.
- View assigned and completed tasks.

**4. Centre Manager Portal**

Provides collection-centre operational management.

- Record physically received donations.
- Manage available inventory.
- Register shelter requirements received from partner organisations.
- Review incoming requests.
- Match inventory with requirements.
- Manage allocations and delivery tasks.

**5. Admin Portal**

Provides administrative visibility and control.

- Manage collection centres.
- Assign centre managers.
- Review shelter requirements.
- Execute allocation operations.
- Inspect allocation details.
- Monitor operational audit events.

### Additional Platform Capabilities

- Cognito-based authentication and role management.
- Email-based account confirmation.
- Server-side role and ownership validation.
- Inventory-aware allocation.
- Coordinate-based matching.
- Idempotency protection for critical operations.
- Audit event recording.
- Presigned S3 proof uploads.
- Responsive interfaces for desktop and mobile.

---

## 5. Technology Stack

### Frontend

| Technology | Purpose |
|---|---|
| React | User interface |
| Vite | Development and build tooling |
| TypeScript | Type-safe application development |
| Tailwind CSS | Styling and responsive design |

### Backend

| Technology | Purpose |
|---|---|
| Python 3.12 | Backend implementation |
| AWS Lambda | Serverless application execution |
| API Gateway HTTP API | API exposure and routing |
| AWS SAM | Infrastructure as Code |
| DynamoDB | Operational data storage |

### AWS Services

| AWS Service | Usage |
|---|---|
| AWS Amplify Gen 3 | Frontend hosting and deployment |
| Amazon Cognito | Authentication and role-based access |
| Amazon API Gateway | HTTP API and JWT authorisation |
| AWS Lambda | Backend business logic |
| Amazon DynamoDB | Donations, inventory, requests and allocations |
| Amazon S3 | Private proof-of-delivery storage |
| Amazon SNS | Operational notifications |
| Amazon CloudWatch | Logs and monitoring |
| AWS CloudFormation | Infrastructure provisioning through SAM |

**Deployment Region:** Asia Pacific (Sydney) — `ap-southeast-2`

---

## 6. System Architecture

The platform follows a serverless architecture built on AWS.

```text
                  USERS
                    |
       +------------+------------+
       |            |            |
     Donor       Requester    Volunteer
       |            |            |
       +------------+------------+
                    |
             React Frontend
                    |
             AWS Amplify Gen 3
                    |
             Amazon Cognito
             Authentication
                    |
             Amazon API Gateway
                HTTP API
                    |
              JWT Authorizer
                    |
             AWS Lambda Functions
                    |
        +-----------+-----------+
        |           |           |
    DynamoDB       S3         SNS
        |
  +-----+---------------------------+
  |             |                   |
Donations    Inventory          Requests
  |             |                   |
  +-------------+-------------------+
                |
           Allocations
                |
          Delivery Tasks
                |
          Volunteer Workflow
                |
        Proof of Delivery
```

### Operational Workflow

1. A donor submits a donation pledge.
2. A collection-centre manager verifies the physical donation and records the received inventory.
3. An individual, family or shelter submits a winter-relief requirement.
4. The system evaluates available inventory against requirements using matching logic.
5. An authorised manager or administrator executes the allocation.
6. Delivery tasks become available to eligible volunteers.
7. Volunteers claim tasks, confirm pickup and complete delivery.
8. Delivery evidence and operational events are recorded.

This workflow provides a coordinated approach to moving donated supplies from collection to delivery.

---

## 7. Database Design

Blanket Run uses Amazon DynamoDB for operational data management.

The backend includes the following tables:

| Table | Responsibility |
|---|---|
| DonationsTable | Donation pledge records |
| CentreInventoryTable | Collection-centre inventory |
| ShelterRequestsTable | Shelter and requester requirements |
| AllocationsTable | Inventory allocation records |
| IdempotencyKeysTable | Duplicate-operation protection |
| AuditEventsTable | Operational audit history |

The platform also uses a secondary index for retrieving requests belonging to individual requesters.

---

## 8. Security and Reliability

Security and operational consistency are important parts of the platform.

Implemented measures include:

- Cognito authentication.
- JWT verification at the API layer.
- Backend role-based authorisation.
- Request ownership checks.
- Private S3 storage for delivery evidence.
- Presigned URLs for controlled proof uploads.
- Idempotency handling for critical operations.
- Inventory and allocation validation.
- Audit event recording.
- Infrastructure managed through AWS SAM.

Sensitive configuration is maintained outside the public source code.

---

## 9. Local Development

### Prerequisites

Install the following:

- Node.js and npm.
- Python 3.12.
- AWS CLI.
- AWS SAM CLI.
- Git.

### Clone the Repository

```bash
git clone https://github.com/Chakridhar9/blanket-run.git
cd blanket-run
```

### Frontend Setup

```bash
cd frontend
npm install
```

Create your local environment file:

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Configure the required environment variables using your own development configuration.

Start the frontend:

```bash
npm run dev
```

Build the frontend:

```bash
npm run build
```

### Backend Setup

Open another terminal:

```bash
cd backend
```

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it on Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Install development dependencies:

```bash
pip install -r requirements-dev.txt
```

Run backend tests:

```bash
pytest
```

Validate the AWS SAM template:

```bash
sam validate
```

Build the backend:

```bash
sam build
```

**Note:** Local development and AWS deployment require appropriate configuration and permissions. Do not commit real credentials, environment files or private keys.

---

## 10. Testing and Validation

The project has undergone backend and frontend validation.

| Validation | Result |
|---|---|
| Backend automated tests | Passed |
| Frontend TypeScript checks | Passed |
| Frontend production build | Passed |
| AWS SAM validation | Passed |
| AWS SAM lint | Passed |
| AWS SAM build | Passed |
| Local testing of five portals | Completed |
| Production frontend deployment | Successful |
| Production application verification | Completed |

The backend test suite passed 55 tests during the final backend validation.

---

## 11. Live Deployment

Blanket Run is deployed on AWS.

**Live Application:**

https://blanket-run-frontend-bxbnnf.amplify.app

**GitHub Repository:**

https://github.com/Chakridhar9/blanket-run

### Deployment Information

| Property | Details |
|---|---|
| Hosting | AWS Amplify Gen 3 |
| Environment | Production |
| Region | ap-southeast-2 |
| Frontend deployment | `bh30kovke8` |
| Backend | AWS Lambda and API Gateway |
| Database | Amazon DynamoDB |

The frontend and backend are deployed using AWS infrastructure services.

---

## 12. Project Structure

```text
blanket-run/
│
├── backend/
│   ├── src/
│   │   ├── allocations/
│   │   ├── media/
│   │   ├── post_confirmation/
│   │   ├── shared/
│   │   └── shelters_matching/
│   │
│   ├── tests/
│   │   ├── integration/
│   │   └── unit/
│   │
│   ├── template.yaml
│   ├── samconfig.toml
│   └── requirements-dev.txt
│
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── api/
│   │   ├── auth/
│   │   ├── components/
│   │   │   └── portals/
│   │   ├── pages/
│   │   └── types/
│   │
│   ├── package.json
│   ├── amplify.yml
│   └── vite.config.ts
│
├── docs/
│
├── .gitignore
└── README.md
```

---

## 13. Future Improvements

Potential future enhancements include:

- Expanded collection-centre and shelter network integration.
- More detailed operational analytics.
- Advanced demand forecasting.
- Improved delivery route optimisation.
- Multilingual accessibility.
- Additional notification channels.
- Expanded monitoring and operational reporting.

These are potential improvements rather than claims about currently implemented functionality.

---

## 14. Project Information

**Project Name:** Blanket Run

**Category:** Humanitarian Technology / Cloud Computing / Social Impact

**Platform:** Web Application

**Cloud Provider:** Amazon Web Services

**Deployment:** AWS Production Environment

**Repository:** https://github.com/Chakridhar9/blanket-run

**Live Demo:** https://blanket-run-frontend-bxbnnf.amplify.app

---

## Built for Real-World Humanitarian Impact

Blanket Run aims to make winter-relief distribution more organised, transparent and coordinated.

By connecting donors, collection centres, requesters and volunteers through a unified cloud-based platform, it helps turn individual contributions into a more structured relief distribution process.

**Every blanket matters. Every delivery counts.**