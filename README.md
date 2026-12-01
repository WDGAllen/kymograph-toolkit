# Kymograph toolkit

ImageJ/Fiji macros and Python scripts for converting microtubule movies into kymographs, measuring manually traced runs, and summarizing motility. The repository keeps the geometry-only and intensity-filtered workflows separate because they answer different questions.

## Pipeline at a glance

```text
Movie + MT line ROIs
  └─ macros/GenerateKymographs.ijm
       ├─ one *_kymograph.tif per MT
       ├─ *_MT_ROIs.zip
       └─ *_MT_lengths.csv

For each kymograph, manually trace events in ROI Manager
  ├─ geometry-only: macros/AnalyzeKymographs.ijm
  │    └─ *_detailed_traces.csv → scripts/threshold_motile_rate_velocity.py
  └─ intensity workflow: macros/AnalyzeKymographs_Intensity.ijm
       └─ *_detailed_intensity_traces.csv → scripts/land_vel_dwell_intensity.py
            └─ optional survival cohort preparation/filtering:
                 scripts/threshold_intensity_length_motile_rate_velocity_within.py
```

Use one macro per kymograph. ROI Manager entries should be line/segmented-line traces whose first and last coordinates describe the run; the macros orient endpoints by image Y (time). The supplied calibrations are 0.089 µm/pixel and 0.1 s/frame. Change these constants if acquisition settings differ.

## Which workflow should I use?

### A. Geometry-only threshold workflow

1. Run `GenerateKymographs.ijm` on the movie with MT ROIs loaded.
2. Open each generated kymograph, draw one ROI per visible trace, then run `AnalyzeKymographs.ijm`.
3. Combine detailed trace CSVs with `threshold_motile_rate_velocity.py` using a signed, polarity-corrected displacement threshold. This reports thresholded event/velocity outputs plus broader summaries.

This route does not require fluorescence-intensity measurements.

### B. Intensity workflow (recommended when separating signal from background)

1. Generate kymographs as above.
2. Open the intensity kymograph, trace each candidate event, then run `AnalyzeKymographs_Intensity.ijm`.
3. Use `land_vel_dwell_intensity.py` for landing, event, velocity and dwell summaries. Use the intensity/length/within script below for a stricter cohort.

The intensity macro measures each trace within a polygonal corridor at line widths 1, 2, 3 and 5. It extends the traced segment by the selected width at both ends and reports maximum and mean raw pixel intensity. These values depend on image acquisition and are not calibrated fluorescence units.

### C. Kaplan–Meier / right-censoring: what the supplied script does and does not do

Kymograph traces can be incomplete because observation begins or ends while a motor is already moving. For **run-duration survival** (or another time-to-event outcome), an event that is still ongoing at the movie boundary is right-censored: its observed time is the duration from the observed start to the last observable frame, and its event indicator is 0. A run with a clearly observed release has its observed duration and event indicator 1. Runs that bind after the movie begins are left-truncated for a landing-to-release question; decide whether that cohort is eligible before analysis. Do not count a trace that merely enters from a spatial edge as a newly observed binding.

The Prism input should therefore contain one row per eligible run and at least: group, observed duration, and release/event indicator (1 = release observed; 0 = right-censored at movie end). In Prism's survival table, enter censored observations as censored at their observed follow-up time according to Prism's event/censor convention. Confirm the selected convention in Prism before pasting data. Kaplan–Meier estimates the probability that a run has not yet released by time *t* while retaining censored runs in the risk set until their censoring time.

**The included `threshold_intensity_length_motile_rate_velocity_within.py` is not a Kaplan–Meier formatter.** It filters to `Binds_Within == 1` **and** `Releases_Within == 1` before applying the intensity and length thresholds. Its output is a complete-run cohort for thresholded motility summaries; it deliberately excludes boundary-incomplete runs, so it cannot itself supply right-censored observations. The macro's `Time_s` is trace duration, not necessarily time-to-release from initial binding. Use `Y_Start`, `Y_End`, `Time_s`, and both boundary flags in the detailed CSV/ROI traces to make a separate survival table, and define the scientific time origin and eligible cohort before assigning censor labels. Do not label every `Releases_Within == 0` record censored automatically: the flag can reflect a spatial endpoint or another image edge, and the event/time origin must be checked against the movie and trace.

The notes mention a 2-pixel edge margin. The supplied macros' boundary flags currently use an edge-touching test (coordinates at the outermost pixel), not a 2-pixel margin. If a 2-pixel rule is required, update and validate that rule before generating boundary flags. The flags describe trace endpoints within the kymograph image; they do not constitute survival status by themselves.

## Files

### Fiji/ImageJ macros

- `macros/GenerateKymographs.ijm` — Reslices each MT ROI into a kymograph; renames MT ROIs sequentially; saves TIFFs, the ROI set, and an MT-length CSV.
- `macros/AnalyzeKymographs.ijm` — Exports trace coordinates, signed displacement, duration, within-image endpoint flags, and a kymograph-wide direction consensus.
- `macros/AnalyzeKymographs_Intensity.ijm` — Exports the same geometry plus mean and maximum trace-corridor intensity at widths 1/2/3/5. (Macro `[Q]` from the notes.)

### Python scripts

All Python scripts expect CSVs exported by the corresponding Fiji macro. Install `numpy` and `pandas` in the Python environment used to run them.

- `scripts/threshold_motile_rate_velocity.py` (source filename `_threshold_motile-rate_velocity_v3.py`) — Aggregates geometry-only traces and applies a polarity-corrected signed displacement threshold; accepts one or multiple input/concentration groups.
- `scripts/land_vel_dwell_intensity.py` (source filename `_land-vel-dwell_v5_intensity.py`) — Aggregates intensity-trace CSVs into landing/event, velocity, dwell, and event-detail outputs. Within-image flags are used by relevant summaries.
- `scripts/threshold_intensity_length_motile_rate_velocity_within.py` — Keeps only traces with both endpoints within the kymograph, then applies maximum-intensity-lw3 and signed-displacement thresholds. Writes events, kymograph summaries and velocity tables. Despite the word “within,” it does not export KM censor indicators.

## Running the Python scripts

Run commands from the directory containing the CSVs, or provide paths/patterns. Quote wildcard patterns so Python—not the shell—expands them. Use `--help` for all options.

Geometry-only example:

```bash
python3 scripts/threshold_motile_rate_velocity.py \
  --threshold-um 0.253 --motor-nM 0.25 \
  --inputs 'Exp006*_detailed_traces.csv' --prefix '260624_geometry_'
```

Intensity cohort example (the command from the notes, with the repository-relative script path):

```bash
python3 scripts/threshold_intensity_length_motile_rate_velocity_within.py \
  --threshold-int 1200 --threshold-um 0.253 --motor-nM 0.25 \
  --inputs 'Exp006*_intensity_traces.csv' \
  --prefix '260624_int_chassis-MAP9_E6_'
```

General intensity summary:

```bash
python3 scripts/land_vel_dwell_intensity.py \
  --inputs '*_detailed_intensity_traces.csv' --motor-nM 0.25 \
  --prefix 'intensity_summary_'
```

The exact accepted filename pattern depends on the macro output suffix. The Q macro saves `*_detailed_intensity_traces.csv`; ensure the input glob matches those files. Thresholds use strict `>` comparisons. `--threshold-int` is in raw image intensity units, and `--threshold-um` is a polarity-corrected signed displacement in micrometres. The sample prefix is just a label and can be changed.

The Python scripts append summary rows to some output CSVs; check the output headers/last row before treating every row as an event in downstream statistics.

## Fiji setup and caveats

1. Load the movie and draw/restore MT line ROIs in ROI Manager.
2. Run the generator macro; it prompts for an output folder and resets ROI Manager at completion.
3. For each kymograph, draw trace ROIs into ROI Manager and run one analysis macro. Each analysis macro saves the renamed ROI set and CSV, then clears ROI Manager/results.
4. Keep the original kymograph and ROI ZIP with the CSVs so endpoints and ambiguous traces can be audited.
5. Direction consensus is computed from the sum of signed X displacement over all traces on one kymograph. Inspect `Consensus_Pos` and `Align_Consensus` when mixed-direction events or near-zero net displacement are plausible.

These macros are supplied analysis aids, not validated detection algorithms. They assume manually curated trace ROIs, a kymograph with time on Y, and consistent calibration. Inspect outputs for each experiment before pooling.
