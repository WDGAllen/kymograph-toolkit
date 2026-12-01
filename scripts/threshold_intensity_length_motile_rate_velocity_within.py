#!/usr/bin/env python3
"""Threshold detailed intensity-trace CSVs by intensity, then signed length.

This script accepts either:
  - legacy single-concentration input: --inputs ... --motor-nM ...
  - numbered multi-concentration input: --input-1 ... --motornM-1 ...

Input files are expected to be the detailed CSVs produced by the intensity
version of the kymograph macro. The script applies two thresholds in order:

  1) intensity threshold on "maximum intensity lw3"
  2) signed length threshold on "length x µm"

Only events with maximum intensity lw3 > --threshold-int are considered for the
length threshold. Only events that then also satisfy length x µm > --threshold-um
are retained in the event and velocity outputs.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

PIXEL_TO_UM = 0.089
FRAME_TO_S = 0.1

EXPECTED_COLUMNS = {
    "run_id": "Run_ID",
    "kymo_id": "Kymo_ID",
    "kymo_x": "Kymo_X",
    "kymo_y": "Kymo_Y",
    "x_start": "X_Start",
    "y_start": "Y_Start",
    "x_end": "X_End",
    "y_end": "Y_End",
    "length_px": "Length_px",
    "length_um": "Length_um",
    "length_µm": "Length_um",
    "time_frames": "Time_frames",
    "time_s": "Time_s",
    "time_sec": "Time_s",
    "binds_within": "Binds_Within",
    "releases_within": "Releases_Within",
    "consensus_pos": "Consensus_Pos",
    "consensus_positive": "Consensus_Pos",
    "align_consensus": "Align_Consensus",
    "maximum_intensity_lw3": "maximum intensity lw3",
    "mean_intensity_lw3": "mean intensity lw3",
}


def expand_input_patterns(patterns: Iterable[str]) -> list[str]:
    files: list[str] = []
    for pattern in patterns:
        expanded = glob.glob(pattern)
        if expanded:
            files.extend(expanded)
        else:
            files.append(pattern)
    seen: set[str] = set()
    unique_files: list[str] = []
    for path in files:
        if path not in seen:
            unique_files.append(path)
            seen.add(path)
    return unique_files


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    drop_cols = []
    rename_map = {}

    for col in df.columns:
        col_str = str(col).strip()
        if not col_str or col_str.lower().startswith("unnamed"):
            drop_cols.append(col)
            continue

        key = col_str.lower().replace(" ", "_")
        if key in EXPECTED_COLUMNS:
            rename_map[col] = EXPECTED_COLUMNS[key]

    if drop_cols:
        df = df.drop(columns=drop_cols)
    if rename_map:
        df = df.rename(columns=rename_map)
    return df


def parse_numbered_input_args(tokens: list[str]) -> list[tuple[list[str], float]]:
    inputs: dict[int, list[str]] = {}
    motors: dict[int, float] = {}
    i = 0

    def is_option(token: str) -> bool:
        return token.startswith("--input-") or token.startswith("--motornM-") or token.startswith("--motor-nM-")

    while i < len(tokens):
        token = tokens[i]

        m = re.match(r"^--input-(\d+)(?:=(.*))?$", token)
        if m:
            idx = int(m.group(1))
            values: list[str] = []
            inline = m.group(2)
            if inline:
                values.append(inline)
            i += 1
            while i < len(tokens) and not is_option(tokens[i]):
                values.append(tokens[i])
                i += 1
            if not values:
                raise ValueError(f"Missing value for --input-{idx}")
            inputs.setdefault(idx, []).extend(values)
            continue

        m = re.match(r"^--motornM-(\d+)(?:=(.*))?$", token)
        if m:
            idx = int(m.group(1))
            value = m.group(2)
            if not value:
                if i + 1 >= len(tokens) or is_option(tokens[i + 1]):
                    raise ValueError(f"Missing value for --motornM-{idx}")
                value = tokens[i + 1]
                i += 2
            else:
                i += 1
            motors[idx] = float(value)
            continue

        m = re.match(r"^--motor-nM-(\d+)(?:=(.*))?$", token)
        if m:
            idx = int(m.group(1))
            value = m.group(2)
            if not value:
                if i + 1 >= len(tokens) or is_option(tokens[i + 1]):
                    raise ValueError(f"Missing value for --motor-nM-{idx}")
                value = tokens[i + 1]
                i += 2
            else:
                i += 1
            motors[idx] = float(value)
            continue

        raise ValueError(f"Unrecognized argument: {token}")

    if not inputs:
        return []

    missing_motors = sorted(set(inputs) - set(motors))
    if missing_motors:
        raise ValueError(
            "Missing matching motor concentration for input block(s): "
            + ", ".join(str(x) for x in missing_motors)
        )

    extra_motors = sorted(set(motors) - set(inputs))
    if extra_motors:
        raise ValueError(
            "Motor concentration supplied without a matching input block(s): "
            + ", ".join(str(x) for x in extra_motors)
        )

    return [(inputs[idx], motors[idx]) for idx in sorted(inputs)]


def build_input_specs(argv: list[str] | None = None) -> tuple[list[tuple[list[str], float]], str, float, float]:
    parser = argparse.ArgumentParser(
        description=(
            "Threshold detailed intensity-trace CSVs and report thresholded event, "
            "kymograph and velocity summaries for events that both bind and release within the kymograph.\n\n"
            "Input modes:\n"
            "  1) Legacy single-concentration mode:\n"
            "     --inputs PATTERN [PATTERN ...] --motor-nM N\n"
            "     Every matched input file uses the same motor concentration.\n\n"
            "  2) Numbered multi-concentration mode:\n"
            "     --input-1 PATTERN --motornM-1 N [--input-2 PATTERN --motornM-2 N ...]\n"
            "     Each numbered pair defines one group of files that share one motor concentration.\n"
            "     Each PATTERN may be a filename or a wildcard such as Exp*MAP9_003.csv.\n\n"
            "Threshold order:\n"
            "  1) The intensity threshold is applied first to maximum intensity lw3.\n"
            "  2) The length threshold is then applied to the remaining events using the\n"
            "     polarity-corrected signed length x in µm.\n"
        ),
        epilog=(
            "Examples:\n"
            "  script.py --inputs Exp*_detailed_intensity_traces.csv --motor-nM 5 --threshold-int 1000 --threshold-um 0.25\n"
            "  script.py --input-1 Exp*MAP9_003.csv --motornM-1 10 --input-2 Control*.csv --motornM-2 5 --threshold-int 1200 --threshold-um 0.25\n"
            "\n"
            "Notes:\n"
            "  - Quote wildcard patterns so your shell does not expand them before Python sees them.\n"
            "  - Intensity units are raw image intensity units from maximum intensity lw3.\n"
            "  - Threshold distance units are micrometres (µm).\n"
            "  - Output filenames include both threshold values and an additional _within tag so separate runs do not overwrite one another.\n"
            "  - The event file ends with one summary row containing the global threshold counts.\n"
            "  - The kymograph and velocity files also end with summary rows for easy inspection.\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--motor-nM",
        type=float,
        help="Motor concentration in nM for all inputs in legacy single-value mode.",
    )
    parser.add_argument(
        "--threshold-int",
        type=float,
        required=True,
        help="Initial intensity threshold for maximum intensity lw3. Events must be greater than this raw intensity value to continue.",
    )
    parser.add_argument(
        "--threshold-um",
        type=float,
        required=True,
        help="Signed length threshold in micrometres (µm). Events must have polarity-corrected length x µm greater than this value after the intensity threshold.",
    )
    parser.add_argument(
        "--prefix",
        type=str,
        default="output_",
        help="Prefix string for the output CSV filenames.",
    )
    parser.add_argument(
        "--inputs",
        type=str,
        nargs="+",
        help="One or more input CSV files or glob patterns, e.g. '*_detailed_intensity_traces.csv'.",
    )

    args, unknown = parser.parse_known_args(argv)

    if any(arg.startswith("--input-") or arg.startswith("--motornM-") or arg.startswith("--motor-nM-") for arg in unknown):
        numbered_specs = parse_numbered_input_args(unknown)
        if args.inputs is not None or args.motor_nM is not None:
            parser.error("Use either the numbered --input-#/--motornM-# form or the legacy --inputs/--motor-nM form, not both.")
        return numbered_specs, args.prefix, args.threshold_int, args.threshold_um

    if unknown:
        parser.error("Unrecognized arguments: " + " ".join(unknown))

    if not args.inputs:
        parser.error("You must provide either --inputs or numbered --input-#/--motornM-# arguments.")

    if args.motor_nM is None:
        parser.error("--motor-nM is required when using --inputs.")

    return [([pattern], args.motor_nM) for pattern in args.inputs], args.prefix, args.threshold_int, args.threshold_um


def read_inputs(input_specs: Iterable[tuple[list[str], float]]) -> pd.DataFrame:
    all_runs: list[pd.DataFrame] = []
    seen_files: dict[str, float] = {}

    for patterns, motor_nM in input_specs:
        expanded = expand_input_patterns(patterns)
        for file_path in expanded:
            if not os.path.exists(file_path):
                print(f"Warning: File {file_path} not found. Skipping.")
                continue

            resolved_path = str(Path(file_path).resolve())
            if resolved_path in seen_files:
                if not np.isclose(seen_files[resolved_path], motor_nM, equal_nan=True):
                    raise RuntimeError(
                        f"Input file {file_path} appears in more than one input block with different motor concentrations ({seen_files[resolved_path]} vs {motor_nM})."
                    )
                continue

            try:
                df = pd.read_csv(file_path)
                if df.empty:
                    continue
                df = normalize_columns(df)
                df["Source_File"] = Path(file_path).name
                df["Source_Path"] = resolved_path
                df["Motor_nM"] = motor_nM
                if "Kymo_ID" not in df.columns:
                    raise RuntimeError(f"Missing Kymo_ID column in {file_path}")
                df["Kymo_Group_ID"] = df["Source_Path"].astype(str) + "::" + df["Kymo_ID"].astype(str)
                all_runs.append(df)
                seen_files[resolved_path] = motor_nM
            except Exception as exc:
                print(f"Warning: Could not read {file_path}. Error: {exc}")

    if not all_runs:
        raise RuntimeError("No data could be loaded from the input files.")

    return pd.concat(all_runs, ignore_index=True)


def polarity_sign(df: pd.DataFrame) -> pd.Series:
    consensus = pd.to_numeric(df["Consensus_Pos"], errors="coerce").fillna(0).astype(int)
    sign = np.where(consensus == 1, 1, -1)
    return pd.Series(sign, index=df.index, dtype="int64")


def sem(series: pd.Series) -> float:
    series = pd.to_numeric(series, errors="coerce").dropna()
    return float(series.sem()) if len(series) > 1 else np.nan


def group_motor_nM(group: pd.DataFrame) -> float:
    values = pd.to_numeric(group["Motor_nM"], errors="coerce").dropna().unique()
    if len(values) == 0:
        return float("nan")
    if len(values) > 1:
        raise RuntimeError(f"Mixed motor concentrations found within a single kymograph group: {values}")
    return float(values[0])


def format_tag(value: float) -> str:
    tag = f"{value:g}"
    return tag.replace("-", "m").replace(".", "p")


def build_event_table(master_df: pd.DataFrame) -> pd.DataFrame:
    master_df = master_df.copy()
    sign = polarity_sign(master_df)

    distance_x_px = pd.to_numeric(master_df["X_End"], errors="coerce") - pd.to_numeric(master_df["X_Start"], errors="coerce")
    distance_y_px = pd.to_numeric(master_df["Y_End"], errors="coerce") - pd.to_numeric(master_df["Y_Start"], errors="coerce")
    length_x_um = pd.to_numeric(master_df["Length_um"], errors="coerce") * sign
    abs_length_x_um = length_x_um.abs()
    time_s = pd.to_numeric(master_df["Time_S"], errors="coerce") if "Time_S" in master_df.columns else pd.to_numeric(master_df["Time_s"], errors="coerce")

    with np.errstate(divide="ignore", invalid="ignore"):
        average_velocity = length_x_um / time_s
        average_velocity = average_velocity.replace([np.inf, -np.inf], np.nan)

    out = pd.DataFrame(
        {
            "Kymo_Group_ID": master_df["Kymo_Group_ID"],
            "Source_File": master_df["Source_File"],
            "Source_Path": master_df["Source_Path"],
            "Motor_nM": master_df["Motor_nM"],
            "Kymo_ID": master_df["Kymo_ID"],
            "Run_ID": master_df["Run_ID"],
            "Kymograph length px": pd.to_numeric(master_df["Kymo_X"], errors="coerce"),
            "Kymograph length µm": pd.to_numeric(master_df["Kymo_X"], errors="coerce") * PIXEL_TO_UM,
            "maximum intensity lw3": pd.to_numeric(master_df["maximum intensity lw3"], errors="coerce"),
            "distance x px": distance_x_px,
            "distance y px": distance_y_px,
            "length x µm": length_x_um,
            "abs length x µm": abs_length_x_um,
            "time s": time_s,
            "average velocity µm/s": average_velocity,
            "binds within": pd.to_numeric(master_df["Binds_Within"], errors="coerce"),
            "releases within": pd.to_numeric(master_df["Releases_Within"], errors="coerce"),
            "consensus_pos": pd.to_numeric(master_df["Consensus_Pos"], errors="coerce"),
        }
    )

    if "Align_Consensus" in master_df.columns:
        out["align_consensus"] = pd.to_numeric(master_df["Align_Consensus"], errors="coerce")

    # Carry the remaining intensity columns through for convenience if present.
    for col in [
        "maximum intensity lw5",
        "maximum intensity lw2",
        "maximum intensity lw1",
        "mean intensity lw5",
        "mean intensity lw3",
        "mean intensity lw2",
        "mean intensity lw1",
    ]:
        if col in master_df.columns and col not in out.columns:
            out[col] = pd.to_numeric(master_df[col], errors="coerce")

    return out


def build_threshold_outputs(master_df: pd.DataFrame, threshold_int: float, threshold_um: float) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    events = build_event_table(master_df)

    n_initial = int(len(events))
    intensity_mask = pd.to_numeric(events["maximum intensity lw3"], errors="coerce") > threshold_int
    n_thresh_int = int(intensity_mask.sum())

    after_int = events[intensity_mask].copy()
    length_mask = pd.to_numeric(after_int["length x µm"], errors="coerce") > threshold_um
    n_thresh_um = int(length_mask.sum())

    filtered = after_int[length_mask].copy()

    p_thresh_int = (n_thresh_int / n_initial) if n_initial > 0 else np.nan
    p_thresh_um = (n_thresh_um / n_thresh_int) if n_thresh_int > 0 else np.nan

    filtered["n initial"] = np.nan
    filtered["n(thresh-int)"] = np.nan
    filtered["n(thresh-um(thresh-int))"] = np.nan
    filtered["p(thresh-int)"] = np.nan
    filtered["p(thresh-um)"] = np.nan

    summary_row = {col: np.nan for col in filtered.columns}
    summary_row["Kymo_Group_ID"] = "SUMMARY"
    summary_row["n initial"] = n_initial
    summary_row["n(thresh-int)"] = n_thresh_int
    summary_row["n(thresh-um(thresh-int))"] = n_thresh_um
    summary_row["p(thresh-int)"] = p_thresh_int
    summary_row["p(thresh-um)"] = p_thresh_um
    filtered = pd.concat([filtered, pd.DataFrame([summary_row])], ignore_index=True)

    # Kymograph-level threshold event rates from the doubly filtered events.
    group_meta = (
        master_df.drop_duplicates(subset=["Kymo_Group_ID"])
        .loc[:, ["Kymo_Group_ID", "Source_File", "Source_Path", "Motor_nM", "Kymo_ID", "Kymo_X", "Kymo_Y"]]
        .copy()
    )
    group_meta["Kymograph length px"] = pd.to_numeric(group_meta["Kymo_X"], errors="coerce")
    group_meta["Kymograph length µm"] = group_meta["Kymograph length px"] * PIXEL_TO_UM
    group_meta = group_meta.drop(columns=["Kymo_X"])

    thresh_counts = filtered.iloc[:-1].groupby("Kymo_Group_ID", dropna=False).size().rename("threshold events") if len(filtered) > 1 else pd.Series(dtype=int)
    kymo_rows = group_meta.set_index("Kymo_Group_ID").join(thresh_counts, how="left")
    kymo_rows["threshold events"] = kymo_rows["threshold events"].fillna(0).astype(int)
    time_s = pd.to_numeric(master_df.drop_duplicates(subset=["Kymo_Group_ID"]).set_index("Kymo_Group_ID")["Kymo_Y"], errors="coerce") * FRAME_TO_S
    kymo_rows["time s"] = time_s.reindex(kymo_rows.index).to_numpy()
    time_min = kymo_rows["time s"] / 60.0
    with np.errstate(divide="ignore", invalid="ignore"):
        kymo_rows["threshold event rate"] = kymo_rows["threshold events"] / (
            kymo_rows["Kymograph length µm"] * kymo_rows["Motor_nM"] * time_min
        )
        kymo_rows["threshold event rate"] = kymo_rows["threshold event rate"].replace([np.inf, -np.inf], np.nan)

    kymo_rows["mean (threshold event rate)"] = np.nan
    kymo_summary = {col: np.nan for col in kymo_rows.columns}
    kymo_summary["Kymo_Group_ID"] = "SUMMARY"
    kymo_summary["mean (threshold event rate)"] = float(kymo_rows["threshold event rate"].mean()) if len(kymo_rows) else np.nan
    kymo_rows = pd.concat([kymo_rows.reset_index(), pd.DataFrame([kymo_summary])], ignore_index=True)
    kymo_rows = kymo_rows[
        [
            "Kymo_Group_ID",
            "Source_File",
            "Source_Path",
            "Motor_nM",
            "Kymo_ID",
            "Kymograph length px",
            "Kymograph length µm",
            "time s",
            "threshold events",
            "threshold event rate",
            "mean (threshold event rate)",
        ]
    ]

    # Event-level velocity output from the same doubly filtered events.
    velocity_rows = filtered.iloc[:-1].copy() if len(filtered) else filtered.copy()
    velocity_rows = velocity_rows[
        [
            "Kymo_Group_ID",
            "Source_File",
            "Source_Path",
            "Motor_nM",
            "Kymo_ID",
            "Run_ID",
            "length x µm",
            "average velocity µm/s",
        ]
    ].rename(columns={"average velocity µm/s": "velocity µm/s"})
    velocity_rows["mean (velocity)"] = np.nan
    vel_summary = {col: np.nan for col in velocity_rows.columns}
    vel_summary["Kymo_Group_ID"] = "SUMMARY"
    vel_summary["mean (velocity)"] = float(velocity_rows["velocity µm/s"].mean()) if len(velocity_rows) else np.nan
    velocity_rows = pd.concat([velocity_rows, pd.DataFrame([vel_summary])], ignore_index=True)

    return filtered, kymo_rows, velocity_rows


def write_outputs(master_df: pd.DataFrame, prefix: str, threshold_int: float, threshold_um: float) -> None:
    events_df, kymos_df, velocity_df = build_threshold_outputs(master_df, threshold_int, threshold_um)
    int_tag = format_tag(threshold_int)
    um_tag = format_tag(threshold_um)

    events_df.to_csv(f"{prefix}int{int_tag}_um{um_tag}_threshold_within_events.csv", index=False)
    kymos_df.to_csv(f"{prefix}int{int_tag}_um{um_tag}_threshold_within_kymos.csv", index=False)
    velocity_df.to_csv(f"{prefix}int{int_tag}_um{um_tag}_threshold_within_velocity.csv", index=False)


def main() -> None:
    input_specs, prefix, threshold_int, threshold_um = build_input_specs()

    try:
        master_df = read_inputs(input_specs)
    except (RuntimeError, ValueError) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    required_cols = [
        "Run_ID",
        "Kymo_ID",
        "Kymo_X",
        "Kymo_Y",
        "X_Start",
        "Y_Start",
        "X_End",
        "Y_End",
        "Length_px",
        "Length_um",
        "Time_s",
        "Binds_Within",
        "Releases_Within",
        "Consensus_Pos",
        "Motor_nM",
        "maximum intensity lw3",
    ]
    missing = [col for col in required_cols if col not in master_df.columns]
    if missing:
        print("Error: The following required columns are missing from one or more input files:")
        print(", ".join(missing))
        sys.exit(1)

    within_df = master_df[
        (pd.to_numeric(master_df["Binds_Within"], errors="coerce") == 1)
        & (pd.to_numeric(master_df["Releases_Within"], errors="coerce") == 1)
    ].copy()

    write_outputs(within_df, prefix, threshold_int, threshold_um)
    print(
        f"Aggregation complete! Generated within-only threshold outputs with prefix '{prefix}' "
        f"(int>{threshold_int:g}, um>{threshold_um:g}) successfully."
    )


if __name__ == "__main__":
    main()
