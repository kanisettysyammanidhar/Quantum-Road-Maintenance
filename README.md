# Quantum-Based Intelligent Road Maintenance Scheduling and Traffic Minimization System (UC-057)

A full-stack academic and engineering web application built with **Flask**, **SQLite (SQLAlchemy)**, **Qiskit Optimization (QAOA on AerSimulator)**, **Classical Branch-and-Bound**, and a responsive **GovTech HTML5/CSS3/JavaScript/Chart.js** dashboard.

> **Academic & Simulated Data Notice:** All road inventory, traffic disruption indices, crew rosters, and conflict constraints included in `dataset/*.csv` are **simulated sample data** created for B.Tech Data Science academic demonstration and evaluation. They do not represent live traffic feeds or official government records.

---

## 1. Problem Statement & Project Objectives

Urban road authorities face a multi-constraint combinatorial scheduling problem when planning road repairs:
- Closing busy arterial roads during peak hours causes severe congestion.
- Closing parallel/adjacent roads or multiple emergency routes simultaneously creates safety hazards.
- Maintenance crews have finite capacity and cannot work on overlapping jobs at the same time.
- Municipal budgets limit how many repairs can be scheduled within a planning window.

**Project Objectives:**
1. Maintain a centralized database of roads, traffic conditions, repair costs, durations, teams, and conflict constraints.
2. Formulate road maintenance scheduling as a constrained multi-objective optimization problem minimizing:
   $$\text{Total Objective Cost} = W_1(\text{Traffic Disruption}) + W_2(\text{Maintenance Cost}) + W_3(\text{Priority Delay}) + W_4(\text{Scheduling Conflicts})$$
3. Implement both a **Classical Optimization Engine** (Branch-and-Bound) and a **Quantum Optimization Engine** (**QAOA** via `qiskit`, `qiskit-optimization`, `qiskit-algorithms`, and `qiskit-aer`).
4. Compare both solvers on **identical inputs**, provide **What-If Policy Simulation**, generate **Explainable Scheduling** justifications, and export **CSV/PDF** reports.

---

## 2. System Architecture

```
+-------------------------------------------------------------------+
|                  Frontend (HTML5 / CSS3 / JS / Chart.js)          |
|  Login | Dashboard | Roads | Traffic | Teams | QAOA | Classical   |
|  Smart Scheduling | Comparison | What-If | Explainable | Reports  |
+---------------------------------+---------------------------------+
                                  | REST API (JSON / Cookie Session)
+---------------------------------v---------------------------------+
|                    Flask Backend (backend/app.py)                 |
|  Routes: auth, roads, traffic, maintenance, teams, optimization,  |
|          schedules, reports, dashboard                            |
+---------------+---------------------------------+-----------------+
                |                                 |
+---------------v---------------+ +---------------v-----------------+
|   Services & Reporting Layer  | |      Optimization Engines       |
|  - analytics.py               | |  - classical_solver.py (B&B)    |
|  - scheduling.py              | |  - qaoa_solver.py (Qiskit QAOA) |
|  - report_service.py (CSV/PDF)| |  - objective_function.py        |
+---------------+---------------+ |  - constraints.py               |
                |                 +---------------------------------+
+---------------v---------------+
|  SQLite Database (SQLAlchemy) |
|  8 Tables + AppSettings       |
+-------------------------------+
```

---

## 3. Technology Stack

- **Frontend:** HTML5, CSS3, Bootstrap 5, Vanilla JavaScript, Chart.js 4.4, Lucide Icons
- **Backend:** Python 3.12, Flask 3.1.3, Flask-CORS, Flask-SQLAlchemy, Werkzeug password hashing, python-dotenv
- **Database:** SQLite + SQLAlchemy ORM
- **Quantum Computing:** Qiskit 2.6.3, Qiskit Optimization 0.7.0, Qiskit Algorithms 0.4.0, Qiskit Aer 0.18.4 (`AerSimulator`, `SamplerV2`)
- **Optimization & Data:** Branch-and-Bound classical solver, Pandas, NumPy, SciPy (`COBYLA`)
- **Reporting & Testing:** ReportLab (PDF), Python `csv`, Pytest

---

## 4. Quantum Optimization & Classical Comparison

### QUBO & QAOA Formulation (`backend/quantum/qaoa_solver.py`)
- Decision variables: $x_{r, s} \in \{0, 1\}$, indicating whether road $r$ is assigned to time slot $s$.
- Constraints encoded without slack-qubit explosion (keeping circuit size practical at $\le 16$ qubits for 4 roads $\times$ 4 time slots):
  - At most one slot per road (or exact one-slot assignment when budget permits).
  - Duration fit ($d_r \le \text{slot\_duration}_s$).
  - Conflicting road closure penalties ($x_{r_1,s} x_{r_2,s}$).
  - Simultaneous emergency route protection.
  - Team capacity spreading & budget overrun penalties.
- Executed using `QAOA(sampler=AerSamplerV2(...), optimizer=COBYLA(...), reps=p, transpiler=...)` wrapped in `MinimumEigenOptimizer`.
- **Documented Fallback:** If finite-shot QAOA sampling does not directly yield a zero-violation bitstring, the solver transparently reports `Fallback Used (QAOA + Repair)` and applies a deterministic greedy constraint-repair heuristic starting from QAOA's best sample. It never fabricates quantum feasibility.

### Classical vs Quantum Comparison Interpretation
- Both engines evaluate the **exact same objective function, weights, roads, slots, teams, and constraints**.
- **Important Scientific Caveat:** Running QAOA on a local classical quantum simulator (`AerSimulator`) incurs statevector circuit simulation overhead and **does not establish quantum advantage** over classical optimization. It demonstrates how combinatorial infrastructure scheduling maps onto gate-based quantum algorithms.

---

## 5. Database Design (`backend/database/models.py`)

1. `admin` (`admin_id`, `username`, `password_hash`, `full_name`, `email`, `phone`, `role`, `department`, `bio`, `created_at`)
2. `roads` (`road_id`, `road_name`, `location`, `area`, `road_condition`, `traffic_level`, `priority`, `repair_cost`, `repair_duration`, `preferred_team`, `emergency_route`, `maintenance_status`)
3. `maintenance` (`maintenance_id`, `road_id`, `assigned_team`, `repair_cost`, `repair_duration`, `maintenance_status`, `notes`, `created_at`)
4. `traffic` (`traffic_id`, `road_id`, `traffic_level`, `estimated_disruption`, `time_period`, `alternative_route`, `data_source`, `recorded_at`)
5. `maintenance_teams` (`team_id`, `team_name`, `specialization`, `availability_status`)
6. `constraints` (`constraint_id`, `road_id`, `constraint_type`, `constraint_value`)
7. `schedules` (`schedule_id`, `road_id`, `team_id`, `maintenance_date`, `start_time`, `end_time`, `slot_label`, `estimated_cost`, `expected_disruption`, `optimization_method`, `objective_score`, `schedule_status`, `explanation`, `created_at`)
8. `optimization_runs` (`run_id`, `algorithm`, `objective_score`, `execution_time`, `total_cost`, `total_disruption`, `priority_penalty`, `conflict_penalty`, `conflict_count`, `constraint_violations`, `feasibility_status`, `details_json`, `created_at`)
9. `app_settings` (`key`, `value`, `updated_at`)
10. `users` (`user_id`, `username`, `email`, `full_name`, `phone`, `address`, `bio`, `password_hash`, `role`, `account_status`, `is_active`, `created_at`, `updated_at`, `last_login_at`)
11. `citizen_reports` (`report_id`, `complaint_id`, `user_id`, `road_id`, `assigned_team_id`, `road_name`, `area`, `district`, `state`, `address`, `issue_type`, `severity`, `priority`, `description`, `remarks`, `photo_paths`, `latitude`, `longitude`, `status`, `admin_notes`, `is_archived`, `created_at`, `updated_at`)
12. `report_updates` (`update_id`, `report_id`, `status`, `remarks`, `updated_by`, `created_at`)
13. `location_sharing_sessions` (`session_id`, `user_id`, `report_id`, `consent_status`, `sharing_status`, `started_at`, `ended_at`, `expires_at`, `last_updated_at`, `latest_latitude`, `latest_longitude`, `latest_accuracy`)
14. `live_locations` (`location_id`, `session_id`, `latitude`, `longitude`, `accuracy`, `recorded_at`)
15. `notifications` (`notification_id`, `user_id`, `team_id`, `report_id`, `target_role`, `title`, `message`, `is_read`, `created_at`)
16. `maintenance_proof` (`proof_id`, `report_id`, `road_id`, `team_id`, `photo_path`, `completion_remarks`, `uploaded_at`)
17. `admin_audit_logs` (`log_id`, `admin_id`, `action`, `affected_table`, `affected_record_id`, `description`, `timestamp`)
18. `security_logs` (`log_id`, `user_id`, `actor_role`, `actor_identifier`, `event_type`, `ip_address`, `timestamp`, `result`)
19. `backup_logs` (`backup_id`, `backup_type`, `file_location`, `backup_status`, `file_size_bytes`, `created_by`, `created_at`)

---

## 6. REST API Endpoints

- **Auth & Profile:** `POST /api/login`, `POST /api/logout`, `GET /api/session`, `GET/PUT /api/profile`, `POST /api/auth/change-password`
- **Roads & Constraints:** `GET/POST /api/roads`, `GET/PUT/DELETE /api/roads/<id>`, `GET/POST /api/constraints`, `DELETE /api/constraints/<id>`
- **Traffic:** `GET/POST /api/traffic`
- **Maintenance:** `GET/POST /api/maintenance`, `PUT /api/maintenance/<id>`
- **Teams:** `GET/POST /api/teams`, `PUT/DELETE /api/teams/<id>`
- **Optimization:** `POST /api/optimize/classical`, `POST /api/optimize/quantum`, `POST /api/optimize/compare`, `POST /api/optimize/what-if`, `GET /api/optimize/results`
- **Schedules:** `GET/POST /api/schedules`, `PUT/DELETE /api/schedules/<id>`
- **Reports:** `GET /api/reports`, `GET /api/reports/export/csv`, `GET /api/reports/export/pdf`
- **Dashboard & Settings:** `GET /api/dashboard/stats`, `GET /api/dashboard/charts`, `GET /api/dashboard/overview`, `GET/PUT /api/settings`
- **Citizen Role Portal:** `POST /api/citizen/register`, `POST /api/citizen/login`, `POST /api/citizen/logout`, `GET /api/citizen/dashboard`, `GET/POST /api/citizen/reports`, `GET /api/citizen/reports/<id>`, `GET /api/citizen/notifications`, `GET/PUT /api/citizen/profile`, `POST /api/citizen/password-reset/request`, `POST /api/citizen/password-reset/confirm`
- **Maps & Live Location Sharing:** `GET /api/maps/geocode`, `GET /api/maps/reverse-geocode`, `POST /api/location/consent`, `POST /api/location/share/start`, `POST /api/location/share/update`, `POST /api/location/share/stop`, `GET /api/admin/location/active`, `GET /api/admin/location/sessions`, `POST /api/admin/location/sessions/<id>/disable`
- **Maintenance Team Role:** `POST /api/team/login`, `POST /api/team/logout`, `GET /api/team/session`, `GET /api/maintenance/jobs`, `PUT /api/maintenance/jobs/<id>/status`, `POST /api/maintenance/jobs/<id>/proof`
- **Admin Complaint, Map, Database & Backup:** `POST /api/admin/login`, `GET /api/admin/dashboard`, `GET /api/admin/reports`, `GET /api/admin/reports/<id>`, `PUT /api/admin/reports/<id>/verify`, `PUT /api/admin/reports/<id>/reject`, `PUT /api/admin/reports/<id>/priority`, `GET /api/admin/map/complaints`, `GET /api/admin/database/overview`, `GET /api/admin/database/records`, `PUT /api/admin/database/records/<table>/<id>`, `POST /api/admin/database/records/<table>/<id>/archive`, `GET /api/admin/database/export`, `POST /api/admin/database/backup`, `GET /api/admin/database/backups`, `POST /api/admin/database/restore`, `GET /api/admin/audit-logs`, `GET /api/admin/security-logs`

---

## 7. Windows VS Code Setup & Running Instructions

Open the `Quantum-Road-Maintenance` folder in **VS Code** and open a **PowerShell** terminal:

### 1. Create a Python Virtual Environment
```powershell
python -m venv venv
```

### 2. Activate the Virtual Environment in Windows PowerShell
```powershell
.\venv\Scripts\Activate.ps1
```
*(If PowerShell blocks script execution, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first.)*

### 3. Install Dependencies
```powershell
pip install -r backend\requirements.txt
```

### 4. Configure Environment Variables (Optional)
```powershell
Copy-Item .env.example .env
```

### 5. Initialize & Seed the SQLite Database
```powershell
python backend\database\seed.py
```

### 6. Start the Flask Server
```powershell
python backend\app.py
```

### 7. Open the Frontend
Open your browser and navigate to:
```
http://127.0.0.1:5000
```

### Demo Credentials (All 3 Roles)
- **Admin Portal (`http://127.0.0.1:5000/login.html`):** Username `syam` | Password `RoadAdmin@2026` *(Optional 2FA demo PIN when enabled in Settings: `482910`)*
- **Citizen Portal (`http://127.0.0.1:5000/user_login.html`):** Username `citizen1` | Password `UserPass@2026` *(or register via `http://127.0.0.1:5000/user_register.html`)*
- **Maintenance Team Portal (`http://127.0.0.1:5000/team_login.html`):** Username `team_alpha` (or `team_beta`, `team_gamma`, `team_delta`) | Password `TeamPass@2026`
> **Security Note:** Change all default demo passwords via **Settings** / **Profile** (or `.env`) before any real deployment.

### Accessing from an Android / iPhone on the Same Wi-Fi Network
`backend\app.py` binds to `0.0.0.0:5000` by default so devices on your local Wi-Fi can connect during development:
1. Find your Windows laptop's Wi-Fi IPv4 address:
   ```powershell
   ipconfig
   ```
   Look for `IPv4 Address` under Wireless LAN adapter Wi-Fi (e.g., `192.168.1.25`).
2. Allow Python / Port `5000` through Windows Defender Firewall if prompted when starting `python backend\app.py`.
3. On your Android phone connected to the **same Wi-Fi**, open Chrome and visit:
   - Citizen Portal: `http://192.168.1.25:5000/user_login.html`
   - Admin Portal: `http://192.168.1.25:5000/login.html`
   - Maintenance Team Portal: `http://192.168.1.25:5000/team_login.html`
4. **GPS Note for Mobile LAN:** Modern mobile browsers require a **secure origin (`https://` or `http://localhost`)** for `navigator.geolocation`. Over plain `http://<LAN-IP>:5000`, mobile browsers may block GPS; citizens can still use the **Search Box**, **Click/Drag Map Marker**, and **Manual Address**, or connect via an HTTPS tunnel / USB `adb reverse tcp:5000 tcp:5000` (which exposes `http://localhost:5000` on Android for full GPS testing!). This application runs locally and is **not** deployed publicly.

---

## 8. Running Automated Tests

With the virtual environment activated:
```powershell
pytest -v
```

---

## 9. Project Limitations & Future Enhancements

- **Simulator Scale Limit:** Classical simulation of quantum statevectors scales exponentially ($2^n$ amplitudes), so QAOA runs are capped at 4–6 roads ($\le 16$ qubits) per batch for interactive speed.
- **Simulated Traffic Inputs:** Traffic disruption scores come from `dataset/traffic.csv` and manual admin inputs rather than live GPS/sensor APIs.
- **Future Enhancements:** Integrate real-time traffic APIs, map-based GIS visualization (Leaflet/Mapbox), multi-day crew shift rostering, and execution on real IBM Quantum QPUs via Qiskit Runtime.
