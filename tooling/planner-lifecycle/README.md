# Manual AgroMega Planner pilot

The shared local Kestra instance hosts two triggerless flows in `agromega.core`.

- `planner-manual-manager` reads the real CORE-1 cohort through the registered AgroMega Plane identity. Its log shows the current state and admission classification of all 16 children. The bridge returns a fixed failure summary on a read error. The flow has no role dispatch.
- `planner-lifecycle-fixture` runs visible eligibility, planning, architecture review, implementation, review, rework and test stages using disposable adapters. The candidate and role evidence are simulated. No live task or checkout is used.

Open the flow in Kestra and click **Execute**. Both flows use a separate user launch job, `local.agromega.kestra-manual-bridge`, listening at `127.0.0.1:18194`. The bridge checks the callback's execution, namespace, flow, and currently running stage against the shared instance API. It reads the shared Kestra administrator configuration in place and obtains the separate Plane key from the existing registered Keychain entry. Neither credential is part of the flow payload.

From this directory, `python3 -B manual_fixture.py` exercises the fixture without Kestra. The manual installer, `python3 -B manual_kestra.py install`, validates both flows against the installed API and checks their triggerless readback. The live smoke evidence is in `configs/planner-lifecycle/manual-pilot-evidence.json` relative to the workspace root.

The existing draft controller is used only by the simulated flow. A real-role rollout still needs its own activation and verification against the full approved cohort.
