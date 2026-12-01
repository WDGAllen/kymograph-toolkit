#!/usr/bin/env python3
"""Aggregate and analyze detailed kymograph trace data.

This version supports multiple input CSVs, optional per-input motor
concentrations, a signed-distance threshold in µm, and writes threshold-specific
output CSVs.

Polarity handling:
- If Consensus_Pos == 1, the kymograph was drawn in the correct direction and
  no sign change is applied.
- If Consensus_Pos == 0, the kymograph was drawn in the reverse direction and
  run sign is flipped so negative x becomes positive motility.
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
    "time_frames": "Time_frames",
    "time_s": "Time_S",
    "time_s": "Time_s",
    "binds_within": "Binds_Within",
    "releases_within": "Releases_Within",
    "consensus_pos": "Consensus_Pos",
    "consensus_positive": "Consensus_Pos",
    "align_consensus": "Align_Consensus",
}

PIXEL_TO_UM = 0.089
FRAME_TO_S = 0.1


def expand_input_patterns(patterns: Iterable[str]) -> list[str]:
    files: list[str] = []
    for pattern in patterns:
        expanded = glob.glob(pattern)
        if expanded:
            files.extend(expanded)
        else:
            files.append(pattern)
    # Preserve order but remove duplicates.
    seen = set()
    unique_files = []
    for path in files:
        if path not in seen:
            unique_files.append(path)
            seen.add(path)
    return unique_files


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Drop index-like columns and standardize header names."""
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
    """Parse --input-1/--motornM-1 style arguments from an unknown token list.

    Each numbered input block can be supplied either as a single quoted glob pattern
    or as one or more shell-expanded filenames/patterns immediately following the
    corresponding --input-N flag.
    """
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
            if inline is not None and inline != "":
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
            if value is None or value == "":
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
            if value is None or value == "":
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


def build_input_specs(argv: list[str] | None = None) -> tuple[list[tuple[list[str], float]], str, float]:
    parser = argparse.ArgumentParser(
        description=(
            "Aggregate and analyze detailed kymograph trace data.\n\n"
            "Input modes:\n"
            "  1) Legacy single-concentration mode:\n"
            "     --inputs PATTERN [PATTERN ...] --motor-nM N\n"
            "     Every matched input file uses the same motor concentration.\n\n"
            "  2) Numbered multi-concentration mode:\n"
            "     --input-1 PATTERN --motornM-1 N [--input-2 PATTERN --motornM-2 N ...]\n"
            "     Each numbered pair defines one group of files that share one motor concentration.\n"
            "     Each PATTERN may be a filename or a wildcard such as Exp*MAP9_003.csv.\n\n"
            "Threshold mode:\n"
            "  The threshold is applied to the polarity-corrected length x in µm.\n"
            "  Only events with length x µm greater than the threshold are retained in\n"
            "  the threshold-specific outputs."
        ),
        epilog=(
            "Examples:\n"
            "  script.py --inputs Exp*_detailed_traces.csv --motor-nM 5 --threshold-um 0.25\n"
            "  script.py --input-1 Exp*MAP9_003.csv --motornM-1 10 --input-2 Control*.csv --motornM-2 5 --threshold-um 0.25\n"
            "\n"
            "Notes:\n"
            "  - Quote wildcard patterns so your shell does not expand them before Python sees them.\n"
            "  - The numbered mode is the best choice when different input files need different motor concentrations.\n"
            "  - You can mix many files into one combined analysis by giving multiple numbered input blocks.\n"
            "  - Threshold units are micrometres (µm).\n"
            "  - The threshold files append one summary row at the end so the mean values\n"
            "    are easy to find."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--motor-nM",
        type=float,
        help="Motor concentration in nM units for all inputs (legacy single-value mode).",
    )
    parser.add_argument(
        "--threshold-um",
        type=float,
        required=True,
        help="Signed length x threshold in micrometres (µm). Only events with corrected length x µm greater than this value are kept in the threshold outputs.",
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
        help="One or more input CSV files or glob patterns, e.g. '*_detailed_traces.csv'.",
    )

    args, unknown = parser.parse_known_args(argv)

    if any(arg.startswith("--input-") or arg.startswith("--motornM-") or arg.startswith("--motor-nM-") for arg in unknown):
        numbered_specs = parse_numbered_input_args(unknown)
        if args.inputs is not None or args.motor_nM is not None:
            parser.error("Use either the numbered --input-#/--motornM-# form or the legacy --inputs/--motor-nM form, not both.")
        return numbered_specs, args.prefix, args.threshold_um

    if unknown:
        parser.error("Unrecognized arguments: " + " ".join(unknown))

    if not args.inputs:
        parser.error("You must provide either --inputs or numbered --input-#/--motornM-# arguments.")

    if args.motor_nM is None:
        parser.error("--motor-nM is required when using --inputs.")

    return [([pattern], args.motor_nM) for pattern in args.inputs], args.prefix, args.threshold_um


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
                df["Kymo_Group_ID"] = df["Source_Path"].astype(str) + "::" + df["Kymo_ID"].astype(str)
                all_runs.append(df)
                seen_files[resolved_path] = motor_nM
            except Exception as exc:
                print(f"Warning: Could not read {file_path}. Error: {exc}")

    if not all_runs:
        raise RuntimeError("No data could be loaded from the input files.")

    return pd.concat(all_runs, ignore_index=True)


def polarity_sign(df: pd.DataFrame) -> pd.Series:
    """Return +1/-1 polarity multiplier from Consensus_Pos only.

    Consensus_Pos == 1 means the kymograph was drawn correctly, so no sign
    change is applied.
    Consensus_Pos == 0 means the kymograph was drawn reversed, so the sign of
    x-based run measurements is flipped.
    """
    consensus = pd.to_numeric(df["Consensus_Pos"], errors="coerce").fillna(0).astype(int)
    sign = np.where(consensus == 1, 1, -1)
    return pd.Series(sign, index=df.index, dtype="int64")


def sem(series: pd.Series) -> float:
    return float(series.sem()) if len(series) > 1 else np.nan


def group_motor_nM(group: pd.DataFrame) -> float:
    values = pd.to_numeric(group["Motor_nM"], errors="coerce").dropna().unique()
    if len(values) == 0:
        return float("nan")
    if len(values) > 1:
        raise RuntimeError(f"Mixed motor concentrations found within a single kymograph group: {values}")
    return float(values[0])


def write_landing_summary(master_df: pd.DataFrame, prefix: str, file_name: str = "landing.csv") -> None:
    landing_records = []
    for kymo_group_id, group in master_df.groupby("Kymo_Group_ID", dropna=False):
        kymo_x = pd.to_numeric(group["Kymo_X"], errors="coerce").iloc[0]
        kymo_y = pd.to_numeric(group["Kymo_Y"], errors="coerce").iloc[0]
        motor_nM = group_motor_nM(group)

        mt_length_um = float(kymo_x) * PIXEL_TO_UM
        time_s = float(kymo_y) * FRAME_TO_S
        time_min = time_s / 60.0
        binding_events = pd.to_numeric(group["Binds_Within"], errors="coerce").fillna(0).sum()

        if mt_length_um > 0 and time_min > 0 and motor_nM > 0:
            landing_rate = binding_events / (mt_length_um * motor_nM * time_min)
        else:
            landing_rate = np.nan

        landing_records.append(
            {
                "Kymo_Group_ID": kymo_group_id,
                "Source_File": group["Source_File"].iloc[0],
                "Source_Path": group["Source_Path"].iloc[0],
                "Motor_nM": motor_nM,
                "Kymo_ID": group["Kymo_ID"].iloc[0],
                "MT length px": kymo_x,
                "MT length µm": mt_length_um,
                "time frames": kymo_y,
                "time s": time_s,
                "binding events": binding_events,
                "landing rate": landing_rate,
            }
        )

    landing_df = pd.DataFrame(landing_records)
    landing_df["total n"] = np.nan
    landing_df["mean landing rate"] = np.nan
    landing_df["SE"] = np.nan

    summary_landing = {
        "total n": landing_df["binding events"].sum(),
        "mean landing rate": landing_df["landing rate"].mean(),
        "SE": sem(landing_df["landing rate"]),
    }
    landing_df = pd.concat([landing_df, pd.DataFrame([summary_landing])], ignore_index=True)
    landing_df.to_csv(f"{prefix}{file_name}", index=False)


def write_events_summary(master_df: pd.DataFrame, prefix: str, file_name: str = "events.csv") -> None:
    event_records = []
    for kymo_group_id, group in master_df.groupby("Kymo_Group_ID", dropna=False):
        kymo_x = pd.to_numeric(group["Kymo_X"], errors="coerce").iloc[0]
        kymo_y = pd.to_numeric(group["Kymo_Y"], errors="coerce").iloc[0]
        motor_nM = group_motor_nM(group)

        mt_length_um = float(kymo_x) * PIXEL_TO_UM
        time_s = float(kymo_y) * FRAME_TO_S
        time_min = time_s / 60.0
        event_count = len(group)

        if mt_length_um > 0 and time_min > 0 and motor_nM > 0:
            event_rate = event_count / (mt_length_um * motor_nM * time_min)
        else:
            event_rate = np.nan

        event_records.append(
            {
                "Kymo_Group_ID": kymo_group_id,
                "Source_File": group["Source_File"].iloc[0],
                "Source_Path": group["Source_Path"].iloc[0],
                "Motor_nM": motor_nM,
                "Kymo_ID": group["Kymo_ID"].iloc[0],
                "MT length px": kymo_x,
                "MT length µm": mt_length_um,
                "time frames": kymo_y,
                "time s": time_s,
                "event count": event_count,
                "event rate": event_rate,
            }
        )

    events_df = pd.DataFrame(event_records)
    events_df["total n"] = np.nan
    events_df["mean event rate"] = np.nan
    events_df["SE"] = np.nan

    summary_events = {
        "total n": events_df["event count"].sum(),
        "mean event rate": events_df["event rate"].mean(),
        "SE": sem(events_df["event rate"]),
    }
    events_df = pd.concat([events_df, pd.DataFrame([summary_events])], ignore_index=True)
    events_df.to_csv(f"{prefix}{file_name}", index=False)


def write_velocity_outputs(master_df: pd.DataFrame, prefix: str) -> None:
    master_df = master_df.copy()
    sign = polarity_sign(master_df)

    velocity_runs_df = pd.DataFrame(
        {
            "Kymo_Group_ID": master_df["Kymo_Group_ID"],
            "Source_File": master_df["Source_File"],
            "Source_Path": master_df["Source_Path"],
            "Motor_nM": master_df["Motor_nM"],
            "Kymo_ID": master_df["Kymo_ID"],
            "Run_ID": master_df["Run_ID"],
        }
    )
    v_px = pd.to_numeric(master_df["Length_px"], errors="coerce") / pd.to_numeric(master_df["Time_frames"], errors="coerce")
    v_um = pd.to_numeric(master_df["Length_um"], errors="coerce") / pd.to_numeric(master_df["Time_s"], errors="coerce")
    velocity_runs_df["velocity px/frame"] = v_px * sign
    velocity_runs_df["velocity µm/s"] = v_um * sign
    velocity_runs_df["total n"] = np.nan
    velocity_runs_df["mean velocity µm/s"] = np.nan
    velocity_runs_df["SE"] = np.nan

    summary_vel_runs = {
        "total n": len(master_df),
        "mean velocity µm/s": velocity_runs_df["velocity µm/s"].mean(),
        "SE": sem(velocity_runs_df["velocity µm/s"]),
    }
    velocity_runs_df = pd.concat([velocity_runs_df, pd.DataFrame([summary_vel_runs])], ignore_index=True)
    velocity_runs_df.to_csv(f"{prefix}velocity_runs.csv", index=False)

    clean_vel_runs = velocity_runs_df.iloc[:-1].copy()
    kymo_vel_records = []
    for kymo_group_id, group in clean_vel_runs.groupby("Kymo_Group_ID", dropna=False):
        kymo_vel_records.append(
            {
                "Kymo_Group_ID": kymo_group_id,
                "Source_File": group["Source_File"].iloc[0],
                "Source_Path": group["Source_Path"].iloc[0],
                "Motor_nM": group["Motor_nM"].iloc[0],
                "Kymo_ID": group["Kymo_ID"].iloc[0],
                "mean velocity px/frame": group["velocity px/frame"].mean(),
                "mean velocity µm/s": group["velocity µm/s"].mean(),
                "SE": sem(group["velocity µm/s"]),
            }
        )
    velocity_kymos_df = pd.DataFrame(kymo_vel_records)
    velocity_kymos_df["summary total n"] = np.nan
    velocity_kymos_df["summary mean velocity µm/s"] = np.nan
    velocity_kymos_df["summary SE"] = np.nan

    summary_vel_kymos = {
        "summary total n": len(velocity_kymos_df),
        "summary mean velocity µm/s": velocity_kymos_df["mean velocity µm/s"].mean(),
        "summary SE": sem(velocity_kymos_df["mean velocity µm/s"]),
    }
    velocity_kymos_df = pd.concat([velocity_kymos_df, pd.DataFrame([summary_vel_kymos])], ignore_index=True)
    velocity_kymos_df.to_csv(f"{prefix}velocity_kymos.csv", index=False)


def write_dwell_outputs(master_df: pd.DataFrame, prefix: str) -> None:
    master_df = master_df.copy()
    sign = polarity_sign(master_df)

    dwell_filter = (pd.to_numeric(master_df["Binds_Within"], errors="coerce").fillna(0) == 1) & (
        pd.to_numeric(master_df["Releases_Within"], errors="coerce").fillna(0) == 1
    )
    filtered_dwell_runs = master_df[dwell_filter].copy()

    dwelltime_runs_df = pd.DataFrame(
        {
            "Kymo_Group_ID": filtered_dwell_runs["Kymo_Group_ID"],
            "Source_File": filtered_dwell_runs["Source_File"],
            "Source_Path": filtered_dwell_runs["Source_Path"],
            "Motor_nM": filtered_dwell_runs["Motor_nM"],
            "Kymo_ID": filtered_dwell_runs["Kymo_ID"],
            "Run_ID": filtered_dwell_runs["Run_ID"],
            "dwell time frames": filtered_dwell_runs["Time_frames"],
            "dwell time s": filtered_dwell_runs["Time_s"],
        }
    )
    dwelltime_runs_df["run length px"] = pd.to_numeric(filtered_dwell_runs["Length_px"], errors="coerce") * sign.loc[
        filtered_dwell_runs.index
    ]
    dwelltime_runs_df["run length µm"] = pd.to_numeric(filtered_dwell_runs["Length_um"], errors="coerce") * sign.loc[
        filtered_dwell_runs.index
    ]
    dwelltime_runs_df["total n"] = np.nan
    dwelltime_runs_df["mean dwell time s"] = np.nan
    dwelltime_runs_df["dwell time SE"] = np.nan
    dwelltime_runs_df["mean run length µm"] = np.nan
    dwelltime_runs_df["run length SE"] = np.nan

    summary_dwell_runs = {
        "total n": len(filtered_dwell_runs),
        "mean dwell time s": dwelltime_runs_df["dwell time s"].mean(),
        "dwell time SE": sem(dwelltime_runs_df["dwell time s"]),
        "mean run length µm": dwelltime_runs_df["run length µm"].mean(),
        "run length SE": sem(dwelltime_runs_df["run length µm"]),
    }
    dwelltime_runs_df = pd.concat([dwelltime_runs_df, pd.DataFrame([summary_dwell_runs])], ignore_index=True)
    dwelltime_runs_df.to_csv(f"{prefix}dwelltime_runs.csv", index=False)

    clean_dwell_runs = dwelltime_runs_df.iloc[:-1].copy()
    kymo_dwell_records = []
    for kymo_group_id, group in clean_dwell_runs.groupby("Kymo_Group_ID", dropna=False):
        kymo_dwell_records.append(
            {
                "Kymo_Group_ID": kymo_group_id,
                "Source_File": group["Source_File"].iloc[0],
                "Source_Path": group["Source_Path"].iloc[0],
                "Motor_nM": group["Motor_nM"].iloc[0],
                "Kymo_ID": group["Kymo_ID"].iloc[0],
                "mean dwell time frames": group["dwell time frames"].mean(),
                "mean dwell time s": group["dwell time s"].mean(),
                "dwell time SE": sem(group["dwell time s"]),
                "mean run length px": group["run length px"].mean(),
                "mean run length µm": group["run length µm"].mean(),
                "run length SE": sem(group["run length µm"]),
            }
        )
    dwelltime_kymos_df = pd.DataFrame(kymo_dwell_records)
    dwelltime_kymos_df["summary total n"] = np.nan
    dwelltime_kymos_df["summary mean dwell time s"] = np.nan
    dwelltime_kymos_df["summary dwell time SE"] = np.nan
    dwelltime_kymos_df["summary mean run length µm"] = np.nan
    dwelltime_kymos_df["summary run length SE"] = np.nan

    summary_dwell_kymos = {
        "summary total n": len(dwelltime_kymos_df),
        "summary mean dwell time s": dwelltime_kymos_df["mean dwell time s"].mean(),
        "summary dwell time SE": sem(dwelltime_kymos_df["mean dwell time s"]),
        "summary mean run length µm": dwelltime_kymos_df["mean run length µm"].mean(),
        "summary run length SE": sem(dwelltime_kymos_df["mean run length µm"]),
    }
    dwelltime_kymos_df = pd.concat([dwelltime_kymos_df, pd.DataFrame([summary_dwell_kymos])], ignore_index=True)
    dwelltime_kymos_df.to_csv(f"{prefix}dwelltime_kymos.csv", index=False)


def write_event_details(master_df: pd.DataFrame, prefix: str, file_name: str = "event_details.csv") -> None:
    master_df = master_df.copy()
    sign = polarity_sign(master_df)

    distance_x_px = pd.to_numeric(master_df["X_End"], errors="coerce") - pd.to_numeric(master_df["X_Start"], errors="coerce")
    distance_y_px = pd.to_numeric(master_df["Y_End"], errors="coerce") - pd.to_numeric(master_df["Y_Start"], errors="coerce")
    length_x_um = pd.to_numeric(master_df["Length_um"], errors="coerce") * sign
    abs_length_x_um = length_x_um.abs()
    time_s = pd.to_numeric(master_df["Time_s"], errors="coerce")

    with np.errstate(divide="ignore", invalid="ignore"):
        average_velocity = length_x_um / time_s
        average_velocity = average_velocity.replace([np.inf, -np.inf], np.nan)

    details = pd.DataFrame(
        {
            "Kymo_Group_ID": master_df["Kymo_Group_ID"],
            "Source_File": master_df["Source_File"],
            "Source_Path": master_df["Source_Path"],
            "Motor_nM": master_df["Motor_nM"],
            "Kymo_ID": master_df["Kymo_ID"],
            "Run_ID": master_df["Run_ID"],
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
    details.to_csv(f"{prefix}{file_name}", index=False)


def write_event_details(master_df: pd.DataFrame, prefix: str, file_name: str = "event_details.csv") -> None:
    master_df = master_df.copy()
    sign = polarity_sign(master_df)

    distance_x_px = pd.to_numeric(master_df["X_End"], errors="coerce") - pd.to_numeric(master_df["X_Start"], errors="coerce")
    distance_y_px = pd.to_numeric(master_df["Y_End"], errors="coerce") - pd.to_numeric(master_df["Y_Start"], errors="coerce")
    length_x_um = pd.to_numeric(master_df["Length_um"], errors="coerce") * sign
    abs_length_x_um = length_x_um.abs()
    time_s = pd.to_numeric(master_df["Time_s"], errors="coerce")

    with np.errstate(divide="ignore", invalid="ignore"):
        average_velocity = length_x_um / time_s
        average_velocity = average_velocity.replace([np.inf, -np.inf], np.nan)

    details = pd.DataFrame(
        {
            "Kymo_Group_ID": master_df["Kymo_Group_ID"],
            "Source_File": master_df["Source_File"],
            "Source_Path": master_df["Source_Path"],
            "Motor_nM": master_df["Motor_nM"],
            "Kymo_ID": master_df["Kymo_ID"],
            "Run_ID": master_df["Run_ID"],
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
    details.to_csv(f"{prefix}{file_name}", index=False)


def format_threshold_tag(threshold_um: float) -> str:
    tag = f"{threshold_um:g}"
    return tag.replace("-", "m").replace(".", "p")


def build_threshold_event_table(master_df: pd.DataFrame, threshold_um: float) -> pd.DataFrame:
    master_df = master_df.copy()
    sign = polarity_sign(master_df)

    distance_x_px = pd.to_numeric(master_df["X_End"], errors="coerce") - pd.to_numeric(master_df["X_Start"], errors="coerce")
    distance_y_px = pd.to_numeric(master_df["Y_End"], errors="coerce") - pd.to_numeric(master_df["Y_Start"], errors="coerce")
    length_x_um = pd.to_numeric(master_df["Length_um"], errors="coerce") * sign
    abs_length_x_um = length_x_um.abs()
    time_s = pd.to_numeric(master_df["Time_s"], errors="coerce")

    with np.errstate(divide="ignore", invalid="ignore"):
        average_velocity = length_x_um / time_s
        average_velocity = average_velocity.replace([np.inf, -np.inf], np.nan)

    passed = pd.DataFrame(
        {
            "Kymo_Group_ID": master_df["Kymo_Group_ID"],
            "Source_File": master_df["Source_File"],
            "Motor_nM": master_df["Motor_nM"],
            "Kymo_ID": master_df["Kymo_ID"],
            "Run_ID": master_df["Run_ID"],
            "Kymograph length px": pd.to_numeric(master_df["Kymo_X"], errors="coerce"),
            "Kymograph length µm": pd.to_numeric(master_df["Kymo_X"], errors="coerce") * PIXEL_TO_UM,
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

    total_n = int(len(master_df))
    thresh_n = int((passed["length x µm"] > threshold_um).sum())
    p_thresh = (thresh_n / total_n) if total_n > 0 else np.nan

    passed = passed[passed["length x µm"] > threshold_um].copy()
    passed["n"] = total_n
    passed["n(thresh)"] = thresh_n
    passed["p(n(thresh))"] = p_thresh
    return passed


def write_threshold_outputs(master_df: pd.DataFrame, prefix: str, threshold_um: float) -> None:
    events = build_threshold_event_table(master_df, threshold_um)
    events.to_csv(f"{prefix}threshold_events.csv", index=False)

    group_meta = (
        master_df.drop_duplicates(subset=["Kymo_Group_ID"])
        .loc[:, ["Kymo_Group_ID", "Source_File", "Motor_nM", "Kymo_ID", "Kymo_X", "Kymo_Y"]]
        .copy()
    )
    group_meta["Kymograph length px"] = pd.to_numeric(group_meta["Kymo_X"], errors="coerce")
    group_meta["Kymograph length µm"] = group_meta["Kymograph length px"] * PIXEL_TO_UM
    group_meta = group_meta.drop(columns=["Kymo_X", "Kymo_Y"])

    thresh_counts = events.groupby("Kymo_Group_ID", dropna=False).size().rename("threshold events")
    kymo_rows = group_meta.set_index("Kymo_Group_ID").join(thresh_counts, how="left")
    kymo_rows["threshold events"] = kymo_rows["threshold events"].fillna(0).astype(int)

    kymo_time_s = pd.to_numeric(master_df.drop_duplicates(subset=["Kymo_Group_ID"]).set_index("Kymo_Group_ID")["Kymo_Y"], errors="coerce") * FRAME_TO_S
    kymo_rows["time s"] = kymo_time_s.reindex(kymo_rows.index).to_numpy()
    time_min = kymo_rows["time s"] / 60.0
    with np.errstate(divide="ignore", invalid="ignore"):
        kymo_rows["threshold event rate"] = kymo_rows["threshold events"] / (
            kymo_rows["Kymograph length µm"] * kymo_rows["Motor_nM"] * time_min
        )
        kymo_rows["threshold event rate"] = kymo_rows["threshold event rate"].replace([np.inf, -np.inf], np.nan)

    kymo_rows["mean (threshold event rate)"] = np.nan
    kymo_summary = {col: np.nan for col in kymo_rows.columns}
    kymo_summary["Kymo_Group_ID"] = "SUMMARY"
    kymo_summary["threshold events"] = int(kymo_rows["threshold events"].sum()) if len(kymo_rows) else 0
    kymo_summary["mean (threshold event rate)"] = float(kymo_rows["threshold event rate"].mean()) if len(kymo_rows) else np.nan
    kymo_rows = pd.concat([kymo_rows.reset_index(), pd.DataFrame([kymo_summary])], ignore_index=True)
    kymo_rows = kymo_rows[
        [
            "Kymo_Group_ID",
            "Source_File",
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
    kymo_rows.to_csv(f"{prefix}threshold_kymos.csv", index=False)

    velocity_rows = events.copy().rename(columns={"average velocity µm/s": "velocity µm/s"})
    velocity_rows["mean (velocity)"] = np.nan
    velocity_summary = {col: np.nan for col in velocity_rows.columns}
    velocity_summary["Kymo_Group_ID"] = "SUMMARY"
    velocity_summary["n"] = int(len(master_df)) if len(master_df) else 0
    velocity_summary["n(thresh)"] = int(len(events))
    velocity_summary["p(n(thresh))"] = (len(events) / len(master_df)) if len(master_df) else np.nan
    velocity_summary["mean (velocity)"] = float(velocity_rows["velocity µm/s"].mean()) if len(velocity_rows) else np.nan
    velocity_rows = pd.concat([velocity_rows, pd.DataFrame([velocity_summary])], ignore_index=True)
    velocity_rows.to_csv(f"{prefix}threshold_velocity.csv", index=False)

def main() -> None:
    input_specs, prefix, threshold_um = build_input_specs()

    try:
        master_df = read_inputs(input_specs)
    except (RuntimeError, ValueError) as exc:
        print(f"Error: {exc}")
        sys.exit(1)

    # Ensure required columns are present before proceeding.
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
        "Time_frames",
        "Time_s",
        "Binds_Within",
        "Releases_Within",
        "Consensus_Pos",
        "Motor_nM",
    ]
    missing = [col for col in required_cols if col not in master_df.columns]
    if missing:
        print("Error: The following required columns are missing from one or more input files:")
        print(", ".join(missing))
        sys.exit(1)

    write_threshold_outputs(master_df, prefix, threshold_um)

    print(f"Aggregation complete! Generated threshold files with prefix '{prefix}' successfully.")


if __name__ == "__main__":
    main()
