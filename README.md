# End-to-end traffic steering in 5G campus networks

M.Sc. thesis, TU Ilmenau. The thesis builds a controller that coordinates traffic steering in the RAN (radio access network: handover of a UE between two cells) and in the 5G core (change of the user plane path of a flow).

Abbreviations: CU = central unit, DNAI = data network access identifier, DU = distributed unit, ML = machine learning, NEF = network exposure function, PSA = PDU session anchor, rt = real-time factor of the RFsim hub, UE = user equipment, ULCL = uplink classifier, UPF = user plane function, xApp = application on the RAN controller platform.

## Lab

- RAN: OpenAirInterface (OAI), one CU, two DUs (one cell each, the same channel), two UEs. `tools/rfsim-hub` connects them in place of the radio and sets the path loss of each link.
- Core: free5GC with one I-UPF (the ULCL) and two PSAs, PSA-A and PSA-B. Both reach the same data network. The NEF changes the PSA of a flow (DNAI `edge` = PSA-B).
- RAN controller platform: FlexRIC.

## Folders

| Folder | Content |
|---|---|
| `Controller/` | RAN controller (xApp in C) and the OAI and FlexRIC patches. `Controller/README.md` |
| `Core/` | start and configuration of the core, core controller `Core/ctrl`, runner `Core/exp/core-run.sh`, free5GC patches, subscriber data (`Core/config/subscribers/`) |
| `Joint/` | joint controller `Joint/ctrl`, runner `Joint/exp/joint-run.sh`, pilots. Columns of all run files: `Joint/exp/DATA.md` |
| `ML/` | training data, model and advisor. `ML/README.md` |
| `RAN/`, `UE/` | configuration and start of the CU, the DUs and the UEs; network namespaces (`RAN/interfaces/netns.sh`) |
| `tools/` | start and stop of the lab, hub, RAN runner `tools/scenario.sh`, evaluation (`tools/analysis/`) |
| `notes/` | design notes and results of each phase. Start: `notes/results-index.md` |
| `upstream/`, `results/`, `build/` | not in git: source trees, run folders, variant programs |

## Controllers (modes of the joint runner)

| Mode | Who decides |
|---|---|
| `none` | nobody |
| `ran` | the RAN controller (handovers) |
| `core` | the core controller (PSA changes) |
| `both` | both controllers, separately |
| `joint` | the joint controller with the rules of the two controllers, one move at a time |
| `joint-new` | the joint controller with the new joint rules. This is the final controller |
| `joint-ml` | `joint-new` with the advice of the ML model |

Main result (final batch, `notes/phase6-joint-controller.md`, section 5.3): share of the seconds in which both UEs are good, mean of 14 timelines: 66.0, 72.2, 76.5, 93.3, 92.8, 94.8 and 91.7 % (modes in the order of the table).

## Versions

| Part | Version |
|---|---|
| OAI | 2026.w46, git cb98db5, with the patches of `Controller/patches/series` |
| FlexRIC | v3.0.0, git 18c3325, with 3 patches (`series`); E2AP v2, KPM v2.03 |
| free5GC | v4.3.0, git ab1280e (AMF, AUSF, NRF, NSSF, PCF, SMF, UDM v1.4.6; UDR v1.4.5; NEF, CHF v1.2.6; UPF v1.2.13), with `Core/patches/` |
| gtp5g | 0.9.13, git 5adc1e8 (phases 1 to 4: 0.9.5) |
| System | Ubuntu 22.04.5, MongoDB 8.0.32, Go 1.26.2, Python 3.10.12, irtt 0.9.0, iperf3 3.9 |

## Build

1. Put OAI, FlexRIC and free5GC with the versions above into `upstream/` (paths: `tools/status.sh`).
2. Apply the patches: `Controller/patches/series` gives the order and the folders. Apply each file of `Core/patches/` in the network function that its name gives.
3. Build OAI and free5GC as their own documents say. OAI options of the lab build: `E2_AGENT=ON`, `E2AP_V2`, `KPM_V2_03`, telnet server.
4. xApp: `Controller/README.md`. Hub: first lines of `tools/rfsim-hub/rfsim-hub.cpp`. ML: `ML/README.md`.
5. The CU and UE variants of the final batch: `notes/phase6-joint-controller.md`, section 5.3.
6. Subscriber data: `Core/config/subscribers/README.md`.

## Start and stop

```bash
sudo CORE_MODE=ulcl RAN/interfaces/netns.sh up      # network namespaces, once after each boot
CORE_MODE=ulcl LAB_MODE=hub A3_MODE=report tools/lab-up.sh; stty sane
# expected: one "ok UEn has IP" line for each UE
tools/lab-down.sh          # RAN only
tools/lab-down.sh all      # RAN and core
```

The runners start a fresh lab for each run and check each run. A run counts only if it is valid: rt at least 0.98 and all checks passed.

| Part | Runner | Results |
|---|---|---|
| RAN | `tools/scenario.sh` | `results/scenario/summary.csv` |
| Core | `Core/exp/core-run.sh` | `results/core-exp/summary.csv` |
| Joint | `Joint/exp/joint-run.sh`, `Joint/exp/batch.sh` | `results/joint/summary.csv` |

`notes/results-index.md` gives the runs, the command and the settings of each result.
