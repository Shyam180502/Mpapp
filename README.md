# Real-time Network Monitoring, Fault Detection, Incident Correlation and Self-Healing Recovery System with Integrated Patch Management

**Project / Dissertation Specification v1.1 Implementation**  
- **Student**: R. Shyamkumar  
- **BITS ID**: 2022WA86132  
- **Course**: CSIWZG628T | BITS Pilani – WILP Division  
- **Supervisor**: Akkash Joseph Rajan  
- **Additional Examiner**: Gopi M  
- **Status**: Enterprise Modular Architecture with Server-Side Pagination & Theme Component  

---

## 1. Enterprise Architecture Overview

This platform has been architected for high-scale enterprise operations handling thousands of devices and telemetry logs. It features **100% server-side pagination, search, and sorting**, a **reusable modular UI component library**, and a **customizable Theme Component** with live color pickers and server-side persistence.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                              ENTERPRISE 3-TIER ARCHITECTURE                            │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  PRESENTATION TIER (Modular JavaScript Components)                                      │
│  • ThemeComponent.js (Color picker, presets, server persistence)                       │
│  • DataTableComponent.js (Server-side pagination, page-size, debounced search, sort)   │
│  • NavigationComponent.js (NOC Ops, Patching, Audit Telemetry, Alerts, Theme Config)   │
│  • BadgeComponent.js & ToastComponent.js                                               │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  APPLICATION & API TIER (FastAPI + WebSockets)                                          │
│  • Paginated API Endpoints (/devices, /incidents, /recovery, /alerts, /patches, /logs) │
│  • Real-time WebSocket Event Bus                                                       │
│  • Policy-driven Recovery Engine (Cooldown + Bounded Retries)                           │
│  • Patch Audit, Risk Ranking & Automated Rollback Service                              │
├────────────────────────────────────────────────────────────────────────────────────────┤
│  DOMAIN & DATA TIER (Clean Architecture Core)                                           │
│  • 5-Trigger Deterministic Hysteresis State Machine (3-fail / 2-heal)                  │
│  • Topological Incident Correlator (Host, VLAN, ISP Scope)                              │
│  • SQLAlchemy 2.0 Persistence (Devices, Incidents, Recovery, Patches, Telemetry Logs)  │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Reusable UI Component Library (`app/dashboard/static/js/components/`)

All user interface material has been decoupled into modular, reusable components so they can be easily leveraged across future modules:

1. **`ThemeComponent.js`**:
   - Manages dynamic CSS variables (`--color-primary`, `--bg-main`, `--bg-card`, `--border-color`, `--text-main`, etc.).
   - Provides an integrated **Theme & Color Configuration Page** with live HTML5 color pickers for Primary Accent, Secondary Accent, Background Canvas, Card Surface, and Borders.
   - Built-in Enterprise Palette Presets: *Navy NOC (Default)*, *Emerald Ops*, *Crimson Alert*, *Slate Blue*, *Amber Cyber*, and *Clean Light Mode*.
   - Server-side persistence via `POST /api/v1/config/theme` into SQLite/SQLAlchemy.
2. **`DataTableComponent.js`**:
   - Enterprise-grade server-side paginated data table.
   - Handles large datasets without client-side memory bloat.
   - Built-in page size selector (10, 25, 50, 100 rows per page), debounced search filter, custom dropdown filters, column sorting, smart page navigation (Prev, 1..N, Next), and dataset summaries.
   - Exposes `.reload()` for real-time WebSocket refreshes without resetting the operator's current page.
3. **`NavigationComponent.js`**:
   - Modular view router managing switching between **NOC Operations & Fault Matrix**, **Patch Lifecycle**, **Historical Telemetry Logs**, **Alert Feed**, and **Theme Configuration**.
4. **`BadgeComponent.js`**:
   - Consistent, accessible status badges for 5-trigger states (`HEALTHY`, `SUSPECT`, `CONFIRMED`, `RESOLVED`), incident scopes (`HOST`, `VLAN`, `ISP_UPSTREAM`), and patch risk levels.
5. **`ToastComponent.js`**:
   - Non-blocking notification toasts for user actions and background events.

---

## 3. Server-Side Paginated Endpoints (`app/api/v1/endpoints.py`)

All data-intensive endpoints return a standardized `PaginatedResponse`:

```json
{
  "items": [...],
  "total": 1250,
  "page": 1,
  "page_size": 25,
  "total_pages": 50,
  "has_next": true,
  "has_prev": false
}
```

- **`GET /api/v1/devices`**: Query params: `page`, `page_size`, `search`, `vlan_id`, `state`, `sort_by`, `sort_order`.
- **`GET /api/v1/incidents`**: Query params: `page`, `page_size`, `scope`, `status`, `search`.
- **`GET /api/v1/recovery/history`**: Query params: `page`, `page_size`, `device_id`, `status`.
- **`GET /api/v1/alerts`**: Query params: `page`, `page_size`, `is_escalation`, `search`.
- **`GET /api/v1/patches`**: Query params: `page`, `page_size`, `risk_level`, `status`, `search`.
- **`GET /api/v1/telemetry/logs`**: Query params: `page`, `page_size`, `device_id`, `trigger_type`.
- **`GET & POST /api/v1/config/theme`**: Persists and returns theme color preferences.

---

## 4. Verification & Automated Tests

All **30 automated tests** pass in ~0.14 seconds:
```powershell
python -m unittest discover tests
```

- State machine tests: 3-failure confirmation, 2-healthy resolution, transient flap suppression (`TC-001`, `TC-007`).
- Topological correlation tests: isolated host, VLAN-wide, ISP upstream (`TC-002`, `TC-005`, `TC-006`).
- Recovery & cooldown tests: policy selection, cooldown guard, retry budget exhaustion & escalation (`TC-008`).
- Patch management tests: baseline comparison, risk ranking, scheduled deployment, health drop & automatic rollback (`TC-009`).
- Server-side pagination tests: verifying page slice bounds, search queries, VLAN filters, and sort orders.
- Theme configuration tests: verifying dynamic color updates and database persistence.

---

## 5. How to Run

1. **Launch the Web Server**:
   ```powershell
   python run_server.py
   ```
2. **Access the Application**:
   - **NOC Dashboard & Theme Configurator**: [http://127.0.0.1:8000/](http://127.0.0.1:8000/)
   - **Interactive OpenAPI Documentation**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
3. **Configure Theme**:
   - Navigate to the **Theme & Color Configuration** tab.
   - Choose a preset or customize accent, background, and surface colors using the color picker.
   - Click **Save & Persist Configuration** to save your palette server-side.
