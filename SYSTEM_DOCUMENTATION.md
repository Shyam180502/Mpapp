# System Methodology, Architecture, Technology Stack, Validation & Verification

**Project:** Real-time Network Monitoring, Fault Detection, Incident Correlation and Self-Healing Recovery System with Integrated Patch Management  
**Specification Baseline:** Software Specification Document v1.1 (`Network_Monitoring_System_Software_Specification_v1.1.docx` / [extracted_spec.txt](file:///c:/Shyam/SEM%208/project3/extracted_spec.txt))  
**Author / Student:** R. Shyamkumar (BITS ID: `2022WA86132`) | Course: `CSIWZG628T` (BITS Pilani – WILP Division)

---

## 1. Methodology

The system is engineered around a **closed-loop autonomic computing methodology** (Monitor → Analyze → Plan → Execute, inspired by Kephart & Chess) implemented as a **Clean Architecture / Ports-and-Adapters Modular Monolith**. Rather than treating telemetry collection, fault correlation, remediation, and patch compliance as disconnected scripts, all stages operate in a deterministic, policy-driven pipeline inside a central orchestrator ([`MonitoringOrchestrator`](file:///c:/Shyam/SEM%208/project3/app/application/monitoring_service.py)).

### 1.0 Closed-Loop Autonomic Methodology Overview

![Closed-Loop Autonomic Network Monitoring and Self-Healing Methodology](docs/images/01_closed_loop_methodology.png)

### 1.1 Dual-Mode Hybrid Telemetry Collection
To evaluate real network behavior safely without risking production outages, telemetry acquisition combines two parallel modes in every 5-second monitoring cycle (`monitoring_interval_seconds: 5` in [policies.yaml](file:///c:/Shyam/SEM%208/project3/config/policies.yaml)):
1. **Real Host Read-Only Mode (`REAL_HOST`)** — Implemented in [`RealHostTelemetryCollector`](file:///c:/Shyam/SEM%208/project3/app/infrastructure/telemetry/host_telemetry.py), which probes the local Windows Wi-Fi host (`real-host-wifi`) strictly in read-only mode using native OS utilities (`ipconfig`, `route print 0.0.0.0`, `ping`, and Python `socket`).
2. **Simulated Multi-VLAN Fleet Mode (`SIMULATED`)** — Implemented in [`SimulatedFleetManager`](file:///c:/Shyam/SEM%208/project3/app/infrastructure/telemetry/fleet_simulator.py), which models 11 deterministic virtual nodes across three segmented VLANs plus an upstream carrier edge:
   - **VLAN 10 (Engineering):** `dev-eng-101`, `dev-eng-102`, `dev-eng-103`, `gw-vlan-10`
   - **VLAN 20 (Operations):** `dev-ops-201`, `dev-ops-202`, `gw-vlan-20`
   - **VLAN 30 (Guest/Lab):** `dev-lab-301`, `dev-lab-302`, `gw-vlan-30`
   - **Upstream Edge (VLAN 0):** `isp-router-01` (`Core-ISP-Edge`)

![Monitored Network Topology and Root-Cause Correlation Scope Map](docs/images/02_network_topology_and_scopes.png)

### 1.2 Five-Trigger Fault Detection with Deterministic Hysteresis
Every monitored device is continuously evaluated across five independent fault triggers defined in [`TriggerType`](file:///c:/Shyam/SEM%208/project3/app/domain/enums.py):
1. `PHYSICAL_LINK` — Interface assignment / non-loopback IP presence
2. `DEFAULT_GATEWAY` — ICMP reachability to the segment default gateway
3. `UPSTREAM_WAN` — External WAN ICMP reachability (`8.8.8.8` with `1.1.1.1` fallback)
4. `DHCP_LEASE` — Lease validity check (detecting APIPA `169.254.x.x` fallback)
5. `DNS_RESOLUTION` — Hostname resolution (`dns.google` lookup)

To eliminate false positives from transient Wi-Fi micro-drops or brief packet loss, [`HysteresisStateMachine`](file:///c:/Shyam/SEM%208/project3/app/domain/state_machine.py) enforces asymmetric confirmation and resolution thresholds:
- **Confirmation Hysteresis (`failures_to_confirm: 3`):** A single failed probe moves a trigger from `HEALTHY` → `SUSPECT`. Only **3 consecutive failed cycles** transition it to `CONFIRMED`. If a healthy probe occurs before reaching 3 failures, the trigger immediately resets to `HEALTHY` (transient flap suppression).
- **Resolution Hysteresis (`healthy_to_resolve: 2`):** Once `CONFIRMED`, **2 consecutive healthy cycles** are required to transition `CONFIRMED` → `RESOLVED`, and subsequent healthy cycles return it to `HEALTHY`.
- **Aggregate Device State:** Computed via priority precedence: `CONFIRMED` > `SUSPECT` > `RESOLVED` > `HEALTHY`.

### 1.3 Topology-Based Incident Correlation
Rather than firing independent alerts for every failing host during a shared infrastructure outage, [`IncidentCorrelator`](file:///c:/Shyam/SEM%208/project3/app/domain/correlation.py) evaluates all `CONFIRMED` devices against [`TopologyGraph`](file:///c:/Shyam/SEM%208/project3/app/domain/correlation.py) in priority order:
1. **`ISP_UPSTREAM` Scope:** If `UPSTREAM_WAN` is `CONFIRMED` across ≥ 2 VLANs (or ≥ 2 devices across ≥ 1 VLAN) while `PHYSICAL_LINK` and `DEFAULT_GATEWAY` remain non-confirmed/healthy, failures are consolidated into one upstream carrier outage incident.
2. **`VLAN` Scope:** For remaining confirmed faults grouped by `vlan_id`, if ≥ 2 devices (or all devices) in a VLAN fail concurrently, they are consolidated into a single VLAN access-switch/segment-gateway incident.
3. **`HOST` Scope:** If a single device fails while its VLAN peers remain healthy, it is classified as an isolated host fault.

### 1.4 Policy-Driven Bounded Self-Healing & Decoupled Alerting
- **Bounded Recovery ([`RecoveryService`](file:///c:/Shyam/SEM%208/project3/app/application/recovery_service.py)):** Maps each `TriggerType` to a YAML policy in [policies.yaml](file:///c:/Shyam/SEM%208/project3/config/policies.yaml) (`reset_interface`, `arp_flush_and_gateway_probe`, `notify_upstream_provider`, `dhcp_release_renew`, `flush_dns_cache`). Each `(device_id, trigger_type)` pair is guarded by:
  - A **cooldown timer** (`cooldown_seconds`: 10s–30s), returning `SKIPPED_COOLDOWN` if invoked too soon.
  - A **bounded retry limit** (`max_retries`: 2 for `UPSTREAM_WAN`, 3 for all others). Exhausting retries marks the attempt and parent incident `ESCALATED`.
  - **Safe Sandbox Mode (`safe_sandbox_mode: true`):** Executes simulated remediation (`[SAFE SANDBOX]`) without mutating the live host or production network.
- **Asynchronous Non-Blocking Alerting ([`AlertService`](file:///c:/Shyam/SEM%208/project3/app/application/alert_service.py)):** Dispatches structured incident notifications and retry-exhaustion escalations to the alert sink independently of recovery execution.

### 1.5 Integrated Patch Lifecycle & Health-Gated Rollback
[`PatchManagementService`](file:///c:/Shyam/SEM%208/project3/app/application/patch_service.py) closes the operational loop between configuration drift and network stability:
1. **Inventory & Baseline Comparison:** Compares each device's OS build, UEFI firmware, and network driver version against `patch_baseline.approved_versions` in [policies.yaml](file:///c:/Shyam/SEM%208/project3/config/policies.yaml).
2. **Quantitative Risk Scoring:** Accumulates risk points (`+40` network driver mismatch, `+30` OS mismatch, `+20` firmware mismatch) and classifies risk as `LOW` (`0`, `COMPLIANT`), `MEDIUM` (`1–29`), `HIGH` (`30–49`), or `CRITICAL` (`≥ 50`).
3. **Scheduled Deployment & Automatic Rollback:** Schedules updates into a maintenance window (`SCHEDULED`), deploys in simulation (`HEALTH_VERIFYING`), and verifies post-patch health. If health degrades below threshold (e.g., simulated drop to `40.0%` vs. `70%` threshold), it transitions to `DEGRADED` and immediately executes an automatic rollback (`ROLLED_BACK`).

![Safety-Bounded Self-Healing Recovery and Patch Auto-Rollback Workflows](docs/images/05_recovery_and_patch_flows.png)

---

## 2. System Architecture

The application is structured as a **3-Tier Clean Architecture Modular Monolith**, keeping domain rules strictly isolated from FastAPI, SQLAlchemy, and OS-level adapters.

### 2.1 High-Level Architectural Diagram

![3-Tier Clean Architecture and Modular Monolith Design](docs/images/03_system_architecture_3tier.png)

### 2.2 Hysteresis & Incident Lifecycle State Flow

```mermaid
stateDiagram-v2
    [*] --> HEALTHY: Initialized
    HEALTHY --> SUSPECT: 1st failed probe
    SUSPECT --> HEALTHY: Healthy probe before 3 failures (Transient flap suppressed)
    SUSPECT --> SUSPECT: 2nd consecutive failed probe
    SUSPECT --> CONFIRMED: 3rd consecutive failed probe (Triggers Correlation, Alert and Recovery)
    CONFIRMED --> CONFIRMED: Failed probe OR 1st healthy probe
    CONFIRMED --> RESOLVED: 2nd consecutive healthy probe
    RESOLVED --> HEALTHY: Subsequent healthy probe
    RESOLVED --> SUSPECT: New fault detected
```

### 2.3 End-to-End Monitoring Cycle Flow
Executed in [`MonitoringOrchestrator.run_monitoring_cycle()`](file:///c:/Shyam/SEM%208/project3/app/application/monitoring_service.py):
1. **Collect Telemetry:** Polls `RealHostTelemetryCollector.collect_all()` and `SimulatedFleetManager.collect_all()`, appending samples to a bounded in-memory ring buffer (caps at 3,000 samples, trimming to the latest 2,000).
2. **Evaluate Hysteresis:** Runs `HysteresisStateMachine.transition()` on all 5 triggers per device and computes `overall_state`.
3. **Correlate Incidents:** Runs `IncidentCorrelator.correlate()` across `CONFIRMED` devices, deduplicates against `active_incidents` by `(scope, trigger_type, vlan_id)`, and transitions cleared incidents to `RESOLVED`.
4. **Alert & Recover:** For newly created incidents, dispatches an alert via `AlertService.send_incident_alert()`, then runs `RecoveryService.execute_recovery()` per affected device, dispatching an escalation alert if `ESCALATED`.
5. **Broadcast State:** `monitoring_worker` pushes a `CYCLE_COMPLETED` event over `/ws`, prompting connected dashboards to reload visible paginated tables and KPIs without losing the operator's current page.

```mermaid
sequenceDiagram
    autonumber
    participant Worker as "monitoring_worker (5s)"
    participant Tel as "Host & Fleet Telemetry"
    participant SM as "HysteresisStateMachine"
    participant Corr as "IncidentCorrelator"
    participant Alert as "AlertService"
    participant Rec as "RecoveryService"
    participant WS as "WebSocketManager"
    participant UI as "NOC Dashboard"

    Worker->>Tel: collect_all() (12 devices x 5 triggers)
    Tel-->>Worker: 60 TelemetrySamples
    Worker->>SM: transition(eval_rec, is_healthy)
    Note over SM: Cycles 1-2: SUSPECT (no incident) | Cycle 3: CONFIRMED
    SM-->>Worker: DeviceFaultRecords (CONFIRMED)
    Worker->>Corr: correlate(fault_records)
    Corr-->>Worker: Consolidated Incident (HOST/VLAN/ISP)
    Worker->>Alert: send_incident_alert(incident)
    Worker->>Rec: execute_recovery(incident, device_id)
    alt Retry Budget Exhausted
        Rec-->>Worker: Status = ESCALATED
        Worker->>Alert: send_incident_alert(is_escalation=True)
    else Within Budget & Outside Cooldown
        Rec-->>Worker: Status = SUCCESS (SAFE SANDBOX)
    end
    Worker->>WS: broadcast(CYCLE_COMPLETED)
    WS->>UI: Reload paginated tables & KPIs
```

### 2.4 Layer & Directory Breakdown

| Layer | Directory / File | Key Responsibilities |
| :--- | :--- | :--- |
| **Entrypoint & Runtime** | [`run_server.py`](file:///c:/Shyam/SEM%208/project3/run_server.py), [`app/main.py`](file:///c:/Shyam/SEM%208/project3/app/main.py) | Uvicorn server launch (`127.0.0.1:8000`), FastAPI lifespan, background worker, CORS, `/ws` endpoint, static dashboard serving |
| **API v1** | [`app/api/v1/endpoints.py`](file:///c:/Shyam/SEM%208/project3/app/api/v1/endpoints.py), [`websocket.py`](file:///c:/Shyam/SEM%208/project3/app/api/v1/websocket.py) | Versioned REST API (`/status`, `/devices`, `/incidents`, `/recovery/history`, `/alerts`, `/patches`, `/telemetry/logs`, `/config/theme`, `/simulate/*`, `/monitor/tick`), WebSocket connection manager |
| **Domain Core** | [`app/domain/`](file:///c:/Shyam/SEM%208/project3/app/domain/state_machine.py) | Framework-free business entities, enums, `HysteresisStateMachine`, `TopologyGraph`, `IncidentCorrelator`, `paginate_collection` |
| **Application** | [`app/application/`](file:///c:/Shyam/SEM%208/project3/app/application/monitoring_service.py) | Use-case orchestration (`MonitoringOrchestrator`), recovery policy enforcement, alert dispatch, patch lifecycle, theme persistence |
| **Infrastructure** | [`app/infrastructure/`](file:///c:/Shyam/SEM%208/project3/app/infrastructure/persistence/models.py) | Windows host telemetry collector, simulated multi-VLAN fault injector, SQLAlchemy 2.0 ORM (`7` tables in `network_monitor.db`) |
| **Core Config** | [`app/core/config.py`](file:///c:/Shyam/SEM%208/project3/app/core/config.py), [`config/policies.yaml`](file:///c:/Shyam/SEM%208/project3/config/policies.yaml) | YAML policy loader (intervals, hysteresis, recovery commands/limits, alerting recipients, patch baselines) |
| **Dashboard UI** | [`app/dashboard/`](file:///c:/Shyam/SEM%208/project3/app/dashboard/index.html) | Modular JS components (`ThemeComponent`, `DataTableComponent`, `NavigationComponent`, `BadgeComponent`, `ToastComponent`) and CSS theme engine |

### 2.5 Persistence Schema (`SQLAlchemy 2.0` / `SQLite`)
Defined in [`app/infrastructure/persistence/models.py`](file:///c:/Shyam/SEM%208/project3/app/infrastructure/persistence/models.py):
- `system_configs`: Key-value JSON store (persists `ui_theme` preferences)
- `devices`: Monitored device inventory, VLAN, mode, role, and metadata
- `telemetry_logs`: Timestamped probe outcomes and latencies
- `incidents`: Correlated incident scope, root cause, affected devices, and lifecycle timestamps
- `recovery_logs`: Policy action, retry counters, status, and sandbox output
- `alert_logs`: Dispatched alerts, recipients, escalation flag, and delivery status
- `patch_logs`: Device OS/firmware/driver versions, risk score, status, and notes

![SQLite Persistence Schema ER Diagram](docs/images/06_database_er_diagram.png)

---

## 3. Technology Used

### 3.1 Implemented Active Stack (Verified in Workspace)

| Category | Technology & Version | Purpose in System |
| :--- | :--- | :--- |
| **Language & Runtime** | Python `3.13.5` (Spec baseline: `3.11+`) | Core backend logic, async worker orchestration, and unit test suite |
| **Web API Framework** | FastAPI `0.121.2` + Starlette | RESTful `/api/v1` endpoints, OpenAPI `/docs` generation, CORS, and WebSocket routing |
| **ASGI Server** | Uvicorn `0.38.0` | Asynchronous HTTP and WebSocket server execution |
| **Data Validation** | Pydantic `2.11.7` | Typed request schemas (`FaultInjectionRequest`, `PatchActionRequest`, `ThemeConfigRequest`) and generic `PaginatedResponse[T]` |
| **Database & ORM** | SQLAlchemy `2.0.44` + SQLite (`network_monitor.db`) | Relational modeling, `scoped_session` persistence, and theme configuration storage |
| **Configuration** | PyYAML `6.0.3` | Parsing externalized operational policies from `config/policies.yaml` |
| **Concurrency** | Python `asyncio` | Non-blocking 5-second background `monitoring_worker` loop and WebSocket broadcasts |
| **Host Telemetry** | Python `subprocess`, `socket`, `re` + Windows CLI (`ipconfig`, `route`, `ping`) | Read-only Windows Wi-Fi interface detection, default gateway discovery, ICMP ping, and DNS resolution |
| **Frontend UI** | HTML5, CSS3 (CSS Variables), Vanilla ES6 JavaScript | Modular zero-framework component library (`DataTableComponent`, `ThemeComponent`, `NavigationComponent`, `BadgeComponent`, `ToastComponent`) |
| **Typography** | Google Fonts (`Plus Jakarta Sans`, `JetBrains Mono`) | High-legibility NOC dashboard typography and monospaced telemetry/IP formatting |
| **Testing** | Python `unittest` (Standard Library) | Automated unit, integration, and end-to-end scenario verification |

> [!NOTE]
> **Specification vs. Implemented Prototype Alignment:** The software specification ([extracted_spec.txt](file:///c:/Shyam/SEM%208/project3/extracted_spec.txt), Section 8) also lists alternative/planned libraries for extended production or lab testing—specifically `psutil`, `icmplib`, `scapy`, `dnspython`, `transitions`, `networkx`, `aiosmtplib`, `Chart.js`, `pytest`, and `Wireshark`. In the current prototype implementation, these capabilities are fulfilled using lightweight, zero-external-dependency implementations (`subprocess`/`socket` host probes, custom deterministic `HysteresisStateMachine`, custom `TopologyGraph`, sink-backed `AlertService`, modular CSS/DOM components, and `unittest`) to ensure reliable execution on Windows without elevated raw-socket drivers.

---

## 4. Validation of Results (Evaluation Metrics & Benchmarks)

Validation measures both **functional correctness** across the 10 specification scenarios (`TC-001`–`TC-010`) and **operational performance/safety metrics** defined in [extracted_spec.txt](file:///c:/Shyam/SEM%208/project3/extracted_spec.txt) (Section 11.3–11.4).

### 4.1 Core Evaluation Metrics

| Evaluation Metric | Definition & Formula / Measurement Mechanism | Observed Prototype Baseline / Configuration |
| :--- | :--- | :--- |
| **Fault Discovery & Confirmation Time (MTTD)** | Time from initial fault injection to `CONFIRMED` state: $(\text{failures\_to\_confirm}) \times (\text{monitoring\_interval}) + \text{cycle\_duration\_ms}$ | `3 cycles × 5s = 15s` nominal confirmation window (`1.0s` ping timeout, `2.0s` probe timeout); cycle duration tracked live via `last_cycle_duration_ms` (`time.perf_counter()`). |
| **Transient Flap Suppression Rate** | Percentage of brief faults lasting $< 3$ cycles that return to `HEALTHY` without generating an `Incident`, recovery execution, or alert | **100% suppression** for 1–2 cycle flaps verified in `TC-007` (`test_transient_flap_suppression_tc007`). |
| **Root-Cause Correlation Accuracy** | Accuracy of classifying `CONFIRMED` faults into `HOST`, `VLAN`, or `ISP_UPSTREAM` scope vs. ground truth | **3/3 deterministic topology scenarios** (`TC-002`, `TC-005`, `TC-006`) classified accurately in unit & end-to-end tests. |
| **Alarm Consolidation Ratio** | Ratio of raw confirmed device faults to consolidated incidents generated | E.g., in `TC-005` (VLAN-10 outage across 4 nodes), **4:1 alarm reduction** (4 failing devices → 1 `VLAN` incident). |
| **Resolution & Recovery Time (MTTR)** | Time from `CONFIRMED` incident to `RESOLVED`: bounded by policy `cooldown_seconds` (`10s`–`30s`), `max_retries` (`2`–`3`), and `2 × 5s = 10s` resolution hysteresis | Verified bounded retry execution (`1/3`, `2/3`, `3/3`) and automatic escalation on attempt 4 (`TC-008`). |
| **Alert Isolation (Non-Blocking)** | Verification that alert generation does not block or delay recovery execution | Verified in `TC-010` (`test_tc010_concurrent_recovery_and_async_alert`) and `AlertService` sink separation. |
| **Patch Compliance & Rollback Safety** | Fleet compliance `%` (`patch_compliance_pct`), weighted `risk_score` (`0`–`90`), and post-patch health gate | Post-patch healthy score `98.5%` → `VERIFIED_HEALTHY`; simulated drop to `40.0%` (`< 70%` threshold) triggers immediate `ROLLED_BACK` (`TC-009`). |
| **API & Suite Execution Benchmark** | Automated test execution time & server-side pagination efficiency | **30/30 automated tests pass in `0.149s`**; server-side pagination caps `page_size` at `500` and bounds `telemetry_history` to `2,000–3,000` records. |

### 4.2 Quantitative Risk-Scoring Benchmark (Patch Management)
Configured in [policies.yaml](file:///c:/Shyam/SEM%208/project3/config/policies.yaml) and enforced in [`PatchManagementService.assess_device()`](file:///c:/Shyam/SEM%208/project3/app/application/patch_service.py):
- **Network Driver Major Mismatch:** `+40` points
- **OS Outdated Build:** `+30` points
- **Firmware Revision Mismatch:** `+20` points
- **Classification Thresholds:** `0` → `LOW` (`COMPLIANT`), `1–29` → `MEDIUM` (`OUTDATED`), `30–49` → `HIGH` (`OUTDATED`), `≥ 50` → `CRITICAL` (`OUTDATED`).

### 4.3 Visual Benchmark & Verification Graphs

![System Validation Benchmarks, Hysteresis Behavior and Test Coverage](docs/images/04_hysteresis_and_benchmarks.png)

> [!IMPORTANT]
> **Specification Benchmark Note:** In [extracted_spec.txt](file:///c:/Shyam/SEM%208/project3/extracted_spec.txt) (Section 11.3), formal numeric production SLA targets for *Discovery time*, *Root-cause accuracy*, and *Resolution time* across large production datasets remain marked `TBD` pending multi-host/VM scale qualification outside the local prototype scope.

---

## 5. Testing and Verification Process

Verification follows a **three-stage validation pipeline**: (1) automated unit & integration testing, (2) end-to-end fault-injection scenario testing (`TC-001`–`TC-010`), and (3) live interactive dashboard & API verification.

### 5.1 Stage 1: Automated Unit, Integration & Scenario Test Suite
Executed via:
```powershell
python -m unittest discover -v tests
```
**Verified Execution Result:** `Ran 30 tests in 0.149s — OK` (all 30 test cases passing with zero skips).

| Test Module | Test Count | Scope & Verified Behaviors |
| :--- | :---: | :--- |
| [`tests/test_state_machine.py`](file:///c:/Shyam/SEM%208/project3/tests/test_state_machine.py) | 6 | Initial `HEALTHY` state, 1-fail `SUSPECT`, 3-fail `CONFIRMED` (`TC-001`), 2-healthy `RESOLVED`, transient flap suppression (`TC-007`), overall device state aggregation |
| [`tests/test_correlation.py`](file:///c:/Shyam/SEM%208/project3/tests/test_correlation.py) | 3 | Isolated host fault (`TC-002`), VLAN-wide segment failure (`TC-005`), cross-VLAN ISP upstream outage (`TC-006`) |
| [`tests/test_recovery.py`](file:///c:/Shyam/SEM%208/project3/tests/test_recovery.py) | 3 | Policy selection & safe-sandbox execution, cooldown enforcement (`SKIPPED_COOLDOWN`), retry budget exhaustion & escalation (`TC-008`) |
| [`tests/test_patching.py`](file:///c:/Shyam/SEM%208/project3/tests/test_patching.py) | 4 | Baseline compliance check, outdated device `CRITICAL` risk ranking, healthy scheduled deployment (`98.5%`), forced health drop (`40.0%`) triggering automatic rollback (`TC-009`) |
| [`tests/test_scenarios.py`](file:///c:/Shyam/SEM%208/project3/tests/test_scenarios.py) | 4 | Multi-cycle `MonitoringOrchestrator` integration tests (with deterministic mock host probe) for `TC-001`, `TC-005`, `TC-006`, and `TC-010` |
| [`tests/test_api_endpoints.py`](file:///c:/Shyam/SEM%208/project3/tests/test_api_endpoints.py) | 10 | `/status` KPIs, server-side pagination slices, search/VLAN filters on `/devices`, pagination on `/incidents`, `/patches`, `/recovery/history`, `/alerts`, `/telemetry/logs`, SQLite-persisted theme config (`GET`/`POST /config/theme`), and `/simulate/clear` |

### 5.2 Stage 2: Specification Test Case Traceability Matrix (`TC-001` – `TC-010`)

Every required test scenario from Section 11.2 of [extracted_spec.txt](file:///c:/Shyam/SEM%208/project3/extracted_spec.txt) maps directly to automated tests and interactive buttons in the dashboard's **Validation & Fault Injection Testing Console** ([index.html](file:///c:/Shyam/SEM%208/project3/app/dashboard/index.html)):

| Test ID | Scenario | Verification Method | Expected & Observed Outcome |
| :--- | :--- | :--- | :--- |
| **TC-001** | Single-host physical link failure | `test_state_machine.py`, `test_scenarios.py`, UI Console | Fault remains `SUSPECT` for cycles 1–2 and transitions to `CONFIRMED` on cycle 3. |
| **TC-002** | Single-host default gateway failure | `test_correlation.py`, UI Console | Classified as `HOST` scope because VLAN peers remain healthy. |
| **TC-003** | DHCP lease fault on one host | `test_recovery.py`, UI Console | Triggers `DHCP_LEASE` detection and `dhcp_release_renew` (`simulated_dhcp_rebind`). |
| **TC-004** | DNS resolution failure | `test_scenarios.py`, UI Console | Triggers `DNS_RESOLUTION` detection and `flush_dns_cache` (`simulated_dns_cache_flush`). |
| **TC-005** | Multiple devices fail on VLAN 10 | `test_correlation.py`, `test_scenarios.py`, UI Console | Consolidated into 1 `VLAN` incident (`VLAN-10 Access Switch or Segment Gateway Failure`). |
| **TC-006** | Upstream outage across VLANs (local links/GWs healthy) | `test_correlation.py`, `test_scenarios.py`, UI Console | Consolidated into 1 `ISP_UPSTREAM` incident (`External ISP / Upstream WAN Carrier Outage`). |
| **TC-007** | Brief link flap (`< 3` cycles) | `test_state_machine.py`, UI Console | Suppressed; resets from `SUSPECT` → `HEALTHY` with 0 incidents or recovery actions. |
| **TC-008** | Recovery repeatedly fails until retry limit | `test_recovery.py`, UI Console | Stops after `max_retries` (3) and transitions attempt & incident to `ESCALATED`. |
| **TC-009** | Patch deployment causes forced health drop | `test_patching.py`, UI Console | Post-patch health drops to `40.0%` (`DEGRADED`) and triggers automatic `ROLLED_BACK`. |
| **TC-010** | Recovery + alert for same confirmed incident | `test_scenarios.py` | Alert record and recovery attempt both created without blocking recovery execution. |

### 5.3 Stage 3: Live Runtime & Manual Operational Verification Process
1. **Launch Server:** Run `python run_server.py` (binds locally to `http://127.0.0.1:8000/`).
2. **Real Host Telemetry Verification:** Confirm `Host-WiFi` (`real-host-wifi`) appears in the Device Telemetry Matrix with live IP, gateway ping latency, WAN reachability, DHCP status, and DNS lookup results.
3. **WebSocket Streaming Verification:** Confirm the header badge displays `LIVE STREAM` and automatically refreshes KPIs and active tables every 5 seconds on `CYCLE_COMPLETED` events (or immediately via **Force Check** / `POST /api/v1/monitor/tick`).
4. **Interactive Fault Injection Walkthrough:** Trigger `TC-001` through `TC-009` in the Operations Console, observe the `SUSPECT` → `CONFIRMED` transitions across 3 cycles, inspect the correlated incident scope and bounded recovery log, verify alert feed entries, and run **Clear Faults / Reset Fleet** (`POST /api/v1/simulate/clear`) to verify 2-cycle `CONFIRMED` → `RESOLVED` → `HEALTHY` recovery.
5. **OpenAPI & Persistence Verification:** Inspect `http://127.0.0.1:8000/docs` for API schema validation and verify theme customization persists across server restarts via SQLite (`network_monitor.db`).

