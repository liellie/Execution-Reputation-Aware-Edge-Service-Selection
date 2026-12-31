# ERIP: Edge Service Selection with Execution Reputation and Interactive Deadline Protection

This repository provides the ERIP dispatcher, the EWMA-CC48 control, and the simulator for the four synthetic workloads in Supplementary Table S6. The calibration samples are included. No external dataset or cluster is needed for these runs.

ERIP estimates execution slowdowns separately for each service class at each site. It uses those estimates to predict how much work remains in the site's shared queue. A slow inference job can therefore change where an interactive request goes without lowering the site's reputation for interactive service.

## Run the simulation

Python 3.10 or later, standard library only. Run from the repository root.

```sh
python3 -m unittest discover -s tests -v
python3 simulate.py
python3 simulate.py --full --output nominal.csv
python3 simulate.py --full --clean --output clean.csv
```

The default run uses seed 73101. The two full runs reproduce the ERIP-F and EWMA-CC48 rows in Supplementary Table S6. Add `--adaptive` to run ERIP-A on the same inputs. Each simulation command writes a new CSV, replacing any file at the chosen path. The default path is `counts.csv`.

Each seed from 73101 through 73124 defines four 60-second plans. Balanced traffic runs at 180 and 350 requests/s, video-heavy traffic at 350, and inference-heavy traffic at 375. Three serial workers share the same five service classes. Added return delays of 5, 18 and 32 ms rotate at 30 seconds. The clean run removes injected execution slowdowns while preserving arrivals and sample indices.

| Slowdowns | Policy | Overall (%) | Interactive (%) | Inference (%) |
| --- | --- | ---: | ---: | ---: |
| On | ERIP-F | 90.32 | 95.42 | 91.95 |
| On | EWMA-CC48 | 88.95 | 93.97 | 91.19 |
| Off | ERIP-F | 97.11 | 99.33 | 98.16 |
| Off | EWMA-CC48 | 94.98 | 98.66 | 96.38 |

Each policy receives 1,807,200 scheduled arrivals per setting. The on-time rate is `100 * hit / n`, with rejected and late requests in the denominator. Use the `all` rows for the overall rate. The five class rows partition those same arrivals. Average the four condition rates within each seed and take paired differences before rounding. With slowdowns, the mean overall gain is 1.36 percentage points (paired 95% t interval, 1.29 to 1.44).

## Dispatcher

- `erip.py` contains the admission rule, execution reputation, queue reconstruction and site score. `Router(profile, prior)` selects fixed protection (ERIP-F). Set `adaptive=True` for ERIP-A.
- `ewma.py` implements the log-ratio smoother. The matched control, EWMA-CC48, shares ordered residual-delay correction with ERIP. It uses a smoothing gain of 0.70 and a penalty weight of 48 ms.
- `simulate.py` generates arrivals and processes replies in timestamp order. Each policy maintains its own queues and receives feedback only from the site it selects.
- `data/calibration.json` contains 16 paired measurements per class and site. Each sample gives execution time and the remaining round-trip time in nanoseconds. Base durations and initial residual delays are in milliseconds. Class profiles store the mean, 90th percentile and standard deviation of normalized execution time, followed by an unused field.

Class indices 0 through 4 correspond to desktop, video, interactive, inference and batch. Use one router and one admission budget per dispatch domain. Process events serially. For a class `h`, pass the vector of site medians `b` to `Budget.allow(h, b)`. If admitted, call `Router.choose(h, t, b)` with the dispatch time in milliseconds. Save the returned site and receipt key and call `Budget.add(b, site)`.

On each reply, including a late one, call `Budget.release(b, site, execution)` and `Router.feedback(h, site, key, execution, round_trip)`. Both durations must be in milliseconds. The implementation assumes one reply per admitted request. It buffers out-of-order replies until earlier assignments at that site have settled.

This release covers the core policies and the four synthetic conditions. The optional ERIP-A run uses these same synthetic workloads. The held-out NEP trace replay, parameter sweeps, other baselines, cluster deployments and two-host experiments are outside the scope of this release.
