Wattson is a Home Assistant custom integration for coordinated Deye home-battery
and Easee EV charging control. It combines live telemetry, day-ahead prices,
solar forecasts and learned house load while keeping the two actuators in
independent fault domains.

Version 0.35.0 adds a whole-horizon joint dispatch candidate in shadow mode.
It evaluates native action alternatives with P50 economics and downside
deadline constraints in a single search, and does not authorize device writes.
Load forecast diagnostics compare fixed, as-issued predictions with completed
Recorder hours. EV energy coverage and taper measurements remain session-scoped.
See the release checks in `docs/wattson/planning_release_gate.md`.

Version 0.34.0 targets a full battery before the first qualifying afternoon
peak, or before the morning start if the expensive periods are contiguous.
Storage is released to the configured minimum throughout that peak; an expired
goal does not authorize an expensive top-up. The goal search ranks policies by
median cost and checks the target against conservative solar. Candidate
optimization and extended price forecasts remain observational.

Version 0.33.0 corrects winter load/rate learning, aligns the full-pack deadline
with afternoon peak release, adds hourly weather and conservative PV feasibility,
and observes longer price forecasts without granting them control. Existing EV
supervision and physical interlocks remain. See
[`winter_review_0330.md`](../../docs/wattson/winter_review_0330.md).

## Runtime design

- `observations.py` normalizes units, finite values, provenance and data quality.
- `snapshot.py` separates raw house-load semantics from derived whole-site load
  and caches price/solar horizons, including tomorrow-only forecast changes.
- `planning_engine.py` is the stable boundary around the pure planner.
- `optimizer.py` builds and scores the 48-hour P10/P50/P90 candidate.
- `reserve.py` resolves the final live reserve once; `deye_compiler.py` translates
  hold/allow intent to native TOU setpoints while keeping discharge at 70 A.
- `physics.py` is the production AC/DC model for projections and economic scoring.
- `decision_ledger.py` keeps hot replay inputs and staged rollout evidence;
  `decision_archive.py` stores bounded daily partitions and `replay.py` reconstructs
  same-version planning without Home Assistant or hardware writes.
- `ev_session.py` owns physical plug-in session identity and observed phase capability.
- `ev_actuation.py` owns offer convergence and bounded start/stop recovery.
- `commands.py` serializes supersedable device batches; `execution.py` retains
  accepted commands, partial failures and separate readback confirmation.
- `runtime.py` keeps Recorder, planning, storage and both hardware workers out of
  the 10-second control tick and rejects obsolete planning results.
- `accounting.py` owns durable monetary/energy totals; `telemetry.py` updates them
  and computes the established counterfactual/diagnostic measurements. Restored
  sensor states are migration candidates, never a second accounting authority.
- `coordinator.py` orchestrates these parts and preserves the public HA entities,
  options and services.

## EV session policy

An unknown vehicle is allowed one verified attempt to use three phases. If two
verified transitions fail, Wattson locks that physical plug-in session to one
phase. The lock is persisted across Home Assistant restarts and is cleared only
when the cable is disconnected or the Easee session counter starts a new session.

Phase count is not vehicle identity. Niro SOC requires validated vehicle identity
and the vehicle backend's actual data timestamp, not just a recently restored HA
entity. A different car never inherits the Niro SOC. Automatic scheduled charging
waits on unknown/stale data; it does not invent an expensive emergency full-charge
plan. An explicitly selected other-car energy request stays bounded and cannot
claim that an unknown SOC has reached 100 percent.

Scheduled-cheapest mode plans necessary energy to the absolute ready-by deadline,
with a separate preview when disconnected. A reliable SOC below the minimum is
recovered regardless of price, using accepted measured session energy to stop
without waiting for another vehicle API update. Counter bursts use elapsed time
since the last accepted counter change; invalid jumps cannot erase the baseline.
Solar-only still permits temporary battery-buffer dips, not sustained support.

Version 0.31.1 probes missing physical Easee feedback independently of its online
heartbeat. After 90 seconds of requested charging without verifiable power or
energy, it requests a zero-current pause and reloads only the Easee integration.
The live offer is restored after feedback returns, never increased on stale data.
Probes are limited to two per continuous unknown-feedback episode and separated
by 30 minutes. A failed recovery raises the existing HA/phone EV alert. Normal
constant readings supported by accepted energy progress do not trigger a probe.
Version 0.31.2 also probes a connected session whose online diagnostic stays
unknown after restart. This is connection recovery only: no current/start command
is authorized until online status and physical feedback are valid.

Version 0.31.4 warns when solar-only mode is exporting at least 500 W while the
mapped Easee enable switch is off. Wattson marks EV control blocked and notifies
through HA and the configured phone service. It respects the explicit off state
and never turns the charger back on automatically. An Easee REST state fallback
was tried in 0.31.3, but the live endpoint returned `ForbiddenServiceException`;
the unverified fallback was removed.

Version 0.31.5 can recover from the solar-only hourly grid-support budget lock
before the next clock hour, but only after stable surplus and fresh independent
measurements prove that net export covers the requested charger offer without
grid import or house-battery discharge.

Version 0.31.6 treats the Easee enable switch as a user-owned master enable.
Normal and safety pauses use Easee's pause command and never switch the charger
off; a charger already disabled by the user remains respected.

Version 0.31.8 scopes the automatic SOC source to the selected EV mode. In
scheduled-cheapest mode, a fresh Niro SOC and an active Easee session identify
the planning target; unreliable Niro plug/GPS states cannot reject that SOC.
Solar-only, full-speed and scheduled-period modes use the bounded generic energy
budget instead of Niro SOC. Stale or missing SOC in scheduled-cheapest still
waits for valid data.

## Evidence And Accounting

Version 0.31.9 retains an accepted SOC anchor throughout the same connected EV
session, including overnight waits and HA restarts. API freshness controls new
samples, not expiry of an established metered SOC projection. A native
15-minute supervisor compares the current plan with charger power and measured
energy, requests replanning and bounded offer retries, and alerts through the
configured mobile notification service when recovery or the deadline is at risk.
The latest check and next check are recorded in `ev_supervision` on site status.
The overnight incident, counterfactual replay and test boundaries are documented
in `docs/wattson/ev_overnight_0319.md`.

Version 0.32.0 keeps a disconnected scheduled-cheapest chart as a Niro-specific
preview using the latest valid SOC sample, including stale samples visibly
marked with their age. This preview never populates control SOC: starting still
requires a verified Easee session and a fresh SOC or a valid same-session energy
anchor. Persistent EV faults repeat at most hourly, with timestamps surviving HA
restarts; an explicit recovery notice is sent only after Easee confirms charging.

Desired plan, service acceptance and physical feedback are separate states.
Battery confirmation requires all requested registers to read back; unavailable
or restored-only values are not proof. A no-write cooldown cannot discard earlier
accepted/failed evidence for the same intent. Write counts mean accepted service
calls, not independently verified physical register writes.

Power-derived energy continues through price outages. Unknown-priced energy is
saved for later reconciliation; period sensors expose `pricing_complete`,
`unpriced_kwh` and `accounting_gap_seconds`. Missing prices do not become free
energy or stop otherwise healthy house-battery control. Current quotes are not
backdated into earlier unknown price intervals. Unobserved restart gaps are
reported, not filled using the post-restart power measurement.

Full replay schema 2 includes normalized inputs, options, previous commitments,
setpoints and version. Legacy records without these inputs are explicitly not
exactly reproducible. The hot ledger holds 96 records; the archive retains 90
calendar days with a 288-record daily/queue cap and explicit drop counters. This
is bounded diagnostic evidence, not unlimited lossless history.

## Verification

```bash
python3 -m compileall -q custom_components/wattson tests sim
python3 -m unittest discover -s tests -v
python3 sim/wattson_sim.py
python3 sim/wattson_backtest.py sim/backtest_data/{winter,spring,summer,autumn}.json
python3 sim/winter_stress.py
python3 sim/wattson_analyze.py --check sim/backtest_data/generated/*.json
```

The local CI workflow defines these checks for branch pushes/pull requests and
manual runs. It has not been published because GitHub access lacks workflow
permission. It contains no deployment steps or live HA credentials. The
20-day study enforces efficiency, worst-day plan-versus-reactive cost, missed
discharge frequency and honest-oracle headroom limits.

## Release and deployment

Refactor 0.31.0 covers the ten ordered reliability boundaries. Its test
results and remaining validation limits are recorded in
[`docs/wattson/refactor_0310.md`](../../docs/wattson/refactor_0310.md).
It was deployed and startup/readback verified on 2026-10-10. Version 0.31.1 fixes
solar pause crashes and the missing-feedback recovery deadlock; see
[`docs/wattson/solar_recovery_0311.md`](../../docs/wattson/solar_recovery_0311.md).
Offline tests do not replace post-deployment physical feedback checks.

`manifest.json` carries the HACS release version; a public-contract test enforces
that `INTEGRATION_VERSION` matches it. Before deployment, run all checks above,
copy the complete `custom_components/wattson` directory, validate Home Assistant's
configuration, restart Home Assistant and verify `sensor.wattson_site_status`,
execution results, tick duration and logs.

Version 0.29.1 treats an expensive local morning/evening window as the
destination of the battery reserve. Once such a window begins, P50/P90,
learned and scarcity floors cannot force grid import while usable battery
remains; the configured hard SOC floor, Protect/manual modes and physical
limits still apply. Energi Data Service all-in prices are also normalized into
their spot and tariff components without changing the all-in value, allowing
the planner to distinguish a real tariff peak from an arbitrary clock hour.

Version 0.29.0 hardens winter operation without changing the 15% hard SOC floor,
the 70 A ceiling, manual modes or solar-EV dip support. The planner now uses the
full 48-hour price horizon, accounts for protected EV energy consistently in its
candidate and replay scoring, and applies forecast-hour outdoor temperatures to
the dated load model. A reserve watchdog releases a native SOC step only when
the measured pack has energy beyond both the base floor and the protected reserve.
TOU belt-register failures retry at most three times before a five-minute backoff,
and the optimizer lifecycle keeps a calendar 90-day evidence window with daily rather
than falsely-independent 15-minute confidence statistics.

Version 0.28.2 lets a current top-priced deficit consume battery energy above
its concrete later reserve instead of letting the uncertainty trajectory pin a
nearly full battery. The release applies only when the current slot is materially
above the horizon mean and a value-backed future reserve remains fully protected.

Version 0.28.1 reprices every battery-reserve obligation on each rolling replan.
Only energy tied to a concrete, materially dearer future deficit remains held;
conservative solar refill and elapsed demand continuously reduce that ledger.
An independent 90-second import watchdog can release one native 5% SOC step when
the remaining raw deficits do not justify the hold. Grid charging now stops at
its explicit SOC target and switches to a named reserve hold only while the
reserve is still economically valid. Site and plan diagnostics expose hard,
learned, economic and uncertainty floors together with destination, price,
confidence, marginal value and watchdog reason.

Version 0.28.0 makes the economic model physically auditable: saturated-only
battery-rate learning, completed-session EV clearing, bounded native-step
discharge release, robust residual P90 load bands, exact setpoint shadow scoring,
and a 15-minute equal-terminal-SOC economic gate.

Version 0.27.2 generalizes the morning bridge to sustained expensive scarcity
windows anywhere in the day. It protects only the incremental P90-load/P10-solar
tail not already covered by the economic trajectory, credits finite conservative
solar refill before each deadline, and releases the reserve through the window.
If the projected battery still cannot reach a material reserve, a last-opportunity
guard buys only the missing energy in real-price, economically valid slots and
publishes explicit native 5% SOC charge targets. Sustained live load misses now
correct P50/P90 forecasts all day with a two-to-six-hour decay. A separate 365-day
hourly model adds season and weekday/weekend context while the established 28-day
high-resolution profile remains the fallback. The staged 48-hour optimizer,
entity IDs, services, manual overrides, 15% hard floor and physical 70 A ceiling
are unchanged.
