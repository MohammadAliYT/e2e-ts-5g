# RAN-only traffic steering: what we built, how we tested it, what we found

Status: 6 Dec 2026. Part 1 of the thesis (traffic steering in the radio access network only). Details and all run data: `notes/ran-ts-comparison.md`; plan and decisions: `notes/ran-ts-test-plan.md`.

## 1. In one paragraph

We built a controller that watches a small 5G network every second and moves a phone to the other radio cell when that gives the phone a better service. We compared it with the standard 3GPP handover rules on six test scenarios, five runs each. The controller is never worse than the best standard setting. It is much better when the uplink of a cell breaks (the cell cannot hear the phones any more), because the standard rules do not see that problem. It cannot fix an overloaded cell, because both cells use the same frequency.

## 2. The lab in simple terms

Everything runs in software on one computer. There is no real radio: a simulator carries the radio signals between the programs.

```
   Phone 1 (UE1)        Phone 2 (UE2, also carries the "urgent" flow)
        \                  /
         \                /
       +--------------------+      sets the distance (path loss) of each phone to each cell,
       |   RFsim hub         |  <-- adds noise at a cell's receiver, and checks that the
       +--------------------+      simulation keeps up with real time
         /                \
   Cell 1 (DU1)        Cell 2 (DU2)          same frequency (band n78, 3.45 GHz, 106 resource blocks, 30 kHz)
         \                /
       +--------------------+
       |   CU               |  <-- one control unit for both cells: it executes the handovers
       +--------------------+
         |            \
         |             +-----------------+
         |             |  RIC (FlexRIC)  |  <-- our controller (an "xApp") runs here
         |             +-----------------+
       +--------------------+
       |  5G core (free5GC) |  <-- registers the phones, carries their data to the internet side
       +--------------------+
         |
       Data network (the "internet" end: ping, iperf3 and irtt servers)
```

| Component | What it is | What it does in our tests |
|---|---|---|
| UE1, UE2 | OAI software phones (`nr-uesoftmodem`, OAI w46) | Send and receive the test traffic. They measure both cells and report the signal strengths to the network. |
| DU1, DU2 | OAI distributed units, one radio cell each | The two cells. They schedule the radio resources and decode what the phones send. |
| CU | OAI central unit, shared by both DUs (F1 split) | Controls the connections. It executes a handover when the controller (or the standard rule) asks for it. |
| RFsim hub | Our own program (`tools/rfsim-hub`) | Connects 2 DUs to 2 UEs. It sets the path loss of each phone-cell link ("walking" = changing these numbers over time) and adds noise at one cell's receiver (a broken uplink). |
| 5G core | free5GC (AMF, SMF, UPF and the other functions), with two small patches | Registers the phones and forwards their data. UE2 has a second data flow with 5QI 82 (urgent, 10 ms delay budget). |
| RIC | FlexRIC, the near-real-time RAN intelligent controller | Collects measurements from the CU and the DUs (E2 interface) and passes commands back. |
| Controller | Our xApp `e2e_ctrl` (C) | Reads the measurements, decides, and asks the CU for a handover. |

Test traffic:
- Ping from each phone 5 times per second: shows the interruption time (the longest gap without a reply).
- Upload traffic (iperf3, 5–14 Mbit/s per phone) in the load and uplink scenarios.
- An "urgent" flow on UE2 (irtt): one small packet every 10 ms in each direction, like the control traffic of a machine. Target: each packet within 9 ms through the radio part.

## 3. What our controller does

Every second the controller:
1. **Collects** measurements from the CU and both DUs: signal strength of the serving and the neighbour cell (from the phone's reports), uplink quality (SNR = signal-to-noise ratio of what the cell receives), data rates, buffers and how full each cell is.
2. **Decides** for each phone with three rules:

| Rule | It moves a phone when ... | Default values |
|---|---|---|
| Coverage | the other cell is clearly stronger | 3 dB stronger in 2 new reports in a row; reports not older than 2 s |
| Uplink degradation | the serving cell can no longer hear the phone well, but the phone still hears the cell | uplink SNR below 10 dB in 2 windows; the other cell at most 6 dB weaker |
| Load | the serving cell is full and the other cell has room | phone's upload buffer ≥ 50 kB, cell ≥ 70 % used, target ≤ 50 % used and at most 4 dB weaker. **Report only** by default (see section 7) |

3. **Guards** against bad moves: after a move the phone stays at least 10 s; a target that failed is blocked for 30 s; a move must be confirmed by the CU within 10 s.
4. **Acts**: it sends a handover command to the CU (E2 RC service model) and writes each decision with its reason to a log.

The standard rules look only at downlink signal strength. The controller also looks at uplink quality and load, and it waits for a clear difference before it moves a phone.

## 4. The baselines (what we compare against)

All 3GPP baselines use the **A3 event**: the phone reports when the neighbour cell is stronger than its own cell by an offset, for a time-to-trigger, and then the network hands it over. The two parameter sets come from 3GPP TR 36.839 (a 3GPP study on mobility):

| Name | Rule | Character |
|---|---|---|
| **B0 (none)** | No handover at all | The phone keeps its cell until the link breaks. Then it reconnects (radio link failure, RLF). |
| **Set-1** | Hand over when the neighbour is **3 dB stronger for 480 ms** | Careful and late: few unnecessary moves. |
| **Set-5** | Hand over when the neighbour is **1 dB weaker** (offset −1 dB) **for 40 ms** | Fast and early: few failed moves, but it jumps back and forth near the border (ping-pong). |
| **Controller** | Our rules (section 3); the CU sends the A3 reports to the controller and does not hand over by itself | |

## 5. The test scenarios

| | Scenario | What happens |
|---|---|---|
| S1 | Coverage | Phone 1 walks from cell 1 to cell 2, then phone 2 walks the other way. |
| S2 | Ping-pong | Phone 1 stays on the border; the two cells change by ±1 dB every 3 s. |
| S3 | Load only | Both phones upload on cell 1, which is too slow for both; cell 2 is empty. |
| S4 | Broken uplink | Noise rises step by step at cell 1's receiver. The phone still hears cell 1 well. |
| S4b | Broken uplink (phone 2) | As S4, at cell 2, for phone 2, the phone with the urgent flow. |
| S5 | Broken uplink + load | As S4, but cell 2 is already busy with phone 2's upload. |
| S6 | Walking + load | Phone 1 walks toward cell 2, which is busy. |

How we measured: 5 valid runs per scenario and mode, each on a freshly started lab. A run is valid only if the simulation kept real time (rt ≥ 0.98) during the test. We count: did the phone keep its connection, handovers, reconnects, the interruption time, upload rate, and for the urgent flow lost and late packets.

## 6. Results

### 6.1 Overview

| Scenario | Controller | Set-1 | Set-5 | B0 (none) | Verdict |
|---|---|---|---|---|---|
| S1 coverage | 1 clean move per phone | 1 clean move | 23 moves per phone (ping-pong) | link breaks, reconnect | Controller = Set-1, better than Set-5 and B0 |
| S2 ping-pong | 0 moves | 0 moves | 20 moves | – | Controller = Set-1, better than Set-5 |
| S3 load only | detects, does not move (by design) | – | – | – | No gain possible (limit, section 7) |
| S4 broken uplink | phone kept in 4 of 5 runs | phone lost 5 of 5 | lost 5 of 5 | lost 5 of 5 | Controller much better |
| S4b broken uplink (urgent phone) | phone kept 5 of 5 | lost 5 of 5 | lost 5 of 5 | lost 5 of 5 | Controller much better |
| S5 broken uplink + load | phone kept 5 of 5, no overload of cell 2 | lost 4 of 4 | lost 5 of 5 | lost 4 of 4 | Controller much better |
| S6 walking + load | 1 clean move | 1 clean move | 23 moves | link breaks, reconnect | Controller = Set-1 |

Over the three broken-uplink scenarios the controller kept the phone connected in **14 of 15 runs (93 %)**. The standard rules kept it in **0 of 43 runs (0 %)**. With 5 runs per group this difference is statistically significant (Fisher exact test, p ≤ 0.001 against all baselines together).

### 6.2 Improvement in percent

Relative change = (controller − baseline) / baseline. Negative = less of a bad thing (better). Values are pooled over the valid runs; "typical" = median run.

| Scenario | Measure | Baseline | Controller | Change |
|---|---|---|---|---|
| S1 vs Set-5 | handovers per walk | 23 | 1 | **−96 %** |
| S1 vs Set-5 | urgent flow: 99 % of UL packets arrive within | 145 ms | 16.7 ms | **−89 %** |
| S1 vs Set-5 | urgent flow: DL packets late or lost | 2.7 % | 0.3 % | **−89 %** |
| S1 vs B0 | reconnects per phone | 1 | 0 | **−100 %** |
| S1 vs B0 | urgent flow: packets lost | 2.6 % | 0 % | **−100 %** |
| S1 vs B0 | urgent flow: UL packets late or lost | 23.7 % | 14.2 % | **−40 %** |
| S1 vs Set-1 | urgent flow: UL packets late or lost | 13.2 % | 14.2 % | +8 % (about the same: the run-to-run spread is larger) |
| S2 vs Set-5 | handovers in 75 s | 20 | 0 | **−100 %** |
| S4 vs all | phone keeps its connection | 0 % (0/15) | 80 % (4/5) | **+80 points** |
| S4 vs all | typical interruption of phone 1 | about 46 s | 0.2 s | **−99 %** |
| S4 vs all | upload rate of phone 1 | 3.2 Mbit/s | 4.3 Mbit/s (incl. the failed run) | **+34 %** |
| S4b vs all | phone keeps its connection | 0 % (0/15) | 100 % (5/5) | **+100 points** |
| S4b vs all | typical interruption of phone 2 | about 46 s | 1.1 s | **−98 %** |
| S4b vs all | upload rate of phone 2 | 3.2 Mbit/s | 5.2 Mbit/s | **+63 %** |
| S4b vs all | urgent flow: packets lost | 34.4 % | 0 % | **−100 %** |
| S4b vs all | urgent flow: UL packets late or lost | 44.2 % | 9.9 % | **−78 %** |
| S4b vs all | urgent flow: DL packets late or lost | 35.4 % | 1.1 % | **−97 %** |
| S5 vs all | phone keeps its connection | 0 % (0/13) | 100 % (5/5) | **+100 points** |
| S5 vs all | typical interruption of phone 1 | about 45 s | 0.2 s | **−99 %** |
| S5 vs all | upload rate of phone 1 | 3.2 Mbit/s | 5.2 Mbit/s | **+63 %** |
| S5 vs all | upload rate of phone 2 (on the busy cell) | 10.5–10.6 Mbit/s | 10.7 Mbit/s | 0 % (no overload) |
| S6 vs Set-5 | handovers | 23 | 1 | **−96 %** |
| S6 vs B0 | typical interruption | 2.0 s | 0.3 s | **−85 %** |
| S6 vs Set-1 | all measures | – | – | the same |
| S3 | total upload (moves on, mode `mlb`, vs no move) | 15.4 Mbit/s | 4.9–11.9 Mbit/s | **−23 % to −68 %**: why the controller does not move here |

Notes on the numbers:
- The S4b urgent-flow values of the baselines come from runs where the simulation ran slightly slower than real time (rt 0.956–0.981, below the 0.98 limit). The result was the same in every run, also in the 2 valid ones (34.3–34.6 % lost).
- The upload rate of a lost phone counts as 0 for the time it is lost.

## 7. Shortcomings

What the controller cannot do:
- **Overload with one frequency (S3).** Both cells use the same frequency. Moving a phone to the other cell moves its interference too, and the total goes down (−23 % to −68 %). The controller therefore only reports the overload. The OAI phone cannot measure another frequency (no measurement gaps), so a second frequency would need a large rewrite of the lab. This is a limit of RAN-only steering, and a reason for part 2 (steering in the core network).
- **Slower than A3.** The controller decides once per second and waits for 2 reports, about 2–3 s in total. A3 can react within 40–480 ms. In our tests this did not cost anything (same or shorter interruption), but a faster walk could show it.
- **The urgent target is not met in the uplink.** In every mode 10–14 % of the urgent uplink packets take longer than 9 ms, also without any handover. This is a limit of the software lab, not of the steering. The downlink meets the target (≥ 99 %).

What can go wrong in the lab:
- **OAI failures.** 1 of 30 controller runs failed in S4: the phone's radio link layer broke on a healthy link (invalid acknowledgement numbers, then max retransmissions, then a reconnect). The controller made no wrong decision, but the run counts as a FAIL. Root cause in OAI unknown. Another handover failed once in S5 (`decide-base`) at the random access to the target cell.
- **Real time.** The lab must keep real time (rt ≥ 0.98); some runs were repeated. The urgent flow itself lowers rt a little in S4b (about −0.008, cause unknown).

Limits of the evidence:
- **Small and simple setup.** 2 cells, 2 phones, simulated radio with path loss steps (no fading, no real antennas), designed scenarios. The thresholds (3 dB, 10 dB, …) were set by hand for these scenarios; other networks may need other values.
- **Few runs.** 5 runs per group: only large differences are significant. The large wins (S4, S4b, S5) are significant; the small differences (controller vs Set-1 in S1, S2, S6) are not.
- **The controller depends on the phones' reports.** It needs the neighbour report and some uplink traffic (the ping gives it). Without reports, no decision.

## 8. Conclusion

- In normal mobility (S1, S2, S6) the controller is as good as the best standard setting (Set-1) and much better than the fast setting (Set-5) and than no handover.
- When a cell's uplink breaks (S4, S4b, S5), the standard rules do not see the problem and lose the phone every time. The controller moves the phone in time: 93 % kept instead of 0 %, interruption about 0.2–1 s instead of about 45 s, and the urgent flow loses 0 % instead of 34 % of its packets.
- Overload with two cells on one frequency (S3) cannot be solved in the radio network alone. This leads to part 2 of the thesis (core network steering with ULCL) and part 3 (combined control).
