# DroneAnalytics — Mission assistant (phase 1)

A local guided assistant for civilian mission definition, geometric route
drafting and post-flight log review. No cloud service, extra model download or
API key is needed. This is a rules-based MVP, not a generative AI model.

## Reference and architecture

The requested [support-chat-widget](https://github.com/MohhmadJindoui/support-chat-widget./tree/1a7921bd4e139cbac2b0a2d990b51caf4c829142/NOVA_HOME_GitHub_Ready)
is a frontend-only FAQ prototype. Its local intent/FAQ matching, suggestion
chips, separation of chat UI from controller, and HE/AR/EN language support
inspire the original implementation here. No NOVA Home product content,
branding, CSS or source files are vendored; the source tree does not declare
a license.

- `dashboard/src/components/MissionAgent.jsx`: chat, quick actions, requirements,
  planner settings, report display and JSON export.
- `dashboard/src/services/missionAgent.js`: validation and same-origin API client.
- `backend/routers/mission_agent.py`: bounded read-only chat and comparison API.
- `backend/services/mission_agent.py`: local multilingual intent matching and
  deterministic comparisons over normalized telemetry samples.
- Existing `/plan_mission` and map area input: the operator explicitly selects
  an area; the assistant supplies only the selected draft parameters. Existing
  route generation and map visualization are reused.

## How to run

From the repository root on a development machine with dependencies installed:

```powershell
python -m pip install -r requirements.txt
npm ci
npm run build
python run.py
```

Open the dashboard and click **Mission assistant**. The assistant runs with
the existing offline installer after rebuilding it from this source. Map
packages remain separate. It sends requests only to the local application
server; it does not need an external service. No Windows installer binary
is included in this change.

1. Select **Define mission requirements** and enter the civilian objective,
   at least one numerical constraint, and confirm.
2. Select **Plan route**, enter draft AGL altitude and overlaps, and click
   **Apply to map planner**. Close the panel and draw or edit the area with
   the existing polygon tool. These settings affect subsequent polygons until
   reset; they do not change an existing route automatically. Inputs are
   simulation bounds (1–1000 m, 0–99% overlap), not legal flight limits.
3. Upload telemetry via the existing upload control and select the correct
   mission. Open the assistant, choose **Compare logs**, confirm the height
   reference only if you have verified it, and compare.
4. Review each check and the first five violating normalized rows. Export the
   JSON report, including the confirmed requirements and sample counts.

Requirements are kept in the current dashboard session, not persisted on the
server. Editing them invalidates confirmation. Changing/replacing the selected
log invalidates the displayed comparison.

## Interpretation

| Requirement | Normalized log field | Unit |
|---|---|---|
| Maximum recorded altitude | Altitude_m | m |
| Maximum recorded speed | Speed_m_s | m/s |
| Minimum battery | Battery_pct | % |
| Minimum signal | Signal_pct | % |

A failed check has at least one observed violation. A pass means every
stored sample has a valid value and is within the configured limit. When no
violation is observed but a value is missing/invalid, the result is unknown.
Altitude comparisons are unknown until the operator confirms matching height
references. Numeric extremes are calculated only from available values;
blank values are not substituted with zero. The row index is the normalized
mission-array index (not necessarily the original file line). Not every format
preserves each metric. The assistant never estimates missing telemetry.

The geometric planner is an existing draft tool, not a terrain/obstacle,
airspace, permissions or flight-safety validator. The agent does **not** send
flight commands, connect to live flight controls, certify flight readiness,
or infer missing requirements. It does not compare waypoint correspondence,
coverage, time windows, or camera performance yet; these need validated
source data and explicit baseline definitions. The objective is text for
review, not automatically converted into a flight route.

## Verification

```
python -m tests.test_mission_agent
python -m pytest -q tests/test_mission_agent.py tests/test_dev_proxy.py
npm test
npm run build
```

Next phase: add an optional local language model behind the assistant for
structured requirement extraction and explanation, while retaining explicit
confirmation and deterministic verification. Add versioned mission records and
validated, post-flight plan/log alignment without treating a model's output
as a flight authorization.
