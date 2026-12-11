# Wattson planning release gate

Run on the exact component revision before publishing:

```sh
python3 -m unittest discover -s tests -q
python3 sim/wattson_sim.py
python3 sim/winter_stress.py --check
python3 sim/joint_dispatch_gate.py
```

The joint dispatch replay checks 20 winter scenarios and two December Recorder
fixtures. The December rows are hourly mean site W, PV W, Easee kW and all-in
DKK/kWh, in local midnight-to-midnight order. They are measured-input feasibility
replays, not reconstructions of the forecasts available at the time. Historical
export tariffs are unavailable; the December comparison assigns no export value.
The winter scenarios use a separate perturbed physical trace.

The independent plant integrates native TOU commands, not projected SOC.
Compare energy, cost, physical deadline attainment and common-value terminal
energy. A positive aggregate advantage is necessary but not sufficient:
no additional missed deadlines and worst daily regression at most 0.75 DKK.
The replay result does not authorize live promotion. Require out-of-sample
live observation with usable telemetry and an explicit later rollout decision.

After restart check the running version, current plan, 70 A discharge cap,
TOU readback and measured flow, EV interlock and supervisor state. A projected
future 100% is not confirmation of attainment. Roll back the component revision
rather than restoring the entire Home Assistant instance.
