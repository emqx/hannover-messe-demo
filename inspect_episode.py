#!/usr/bin/env python3
"""Inspect a recorded episode to find where motion starts/ends and tune trim range."""
import argparse
import os
import pandas as pd
import numpy as np
from pathlib import Path

parser = argparse.ArgumentParser(description="Inspect episode movement to find start/end trim points")
parser.add_argument("--dataset", default=os.environ.get("DATASET_PATH", str(Path.home() / ".cache/huggingface/lerobot/Xbox6149/demo3")),
                    help="Path to the dataset directory")
parser.add_argument("--episode", type=int, default=int(os.environ.get("EPISODE", "0")),
                    help="Episode number to inspect")
parser.add_argument("--window", type=int, default=30,
                    help="Steps per summary row (default: 30 = 1 second at 30fps)")
parser.add_argument("--threshold", type=float, default=1.0,
                    help="Movement threshold to consider a window as 'active'")
args = parser.parse_args()

dataset_path = Path(args.dataset)
parquet_file = dataset_path / f"data/chunk-000/episode_{args.episode:06d}.parquet"
df = pd.read_parquet(parquet_file)

print(f"Dataset:  {dataset_path}")
print(f"Episode:  {args.episode}")
print(f"Steps:    {len(df)}")
print(f"Columns:  {list(df.columns)}")
print()

actions = np.stack(df["action"].values)
deltas = np.abs(np.diff(actions, axis=0)).sum(axis=1)

print(f"{'Steps':>13}  {'Movement':>10}  {'Bar'}")
print("-" * 60)

active_start = None
active_end = None

for i in range(0, len(deltas), args.window):
    chunk = deltas[i:i + args.window]
    total = chunk.sum()
    bar = "#" * min(int(total / 2), 50)
    print(f"  {i:4d} - {min(i + args.window - 1, len(deltas) - 1):4d}  {total:10.2f}  {bar}")

    if total > args.threshold:
        if active_start is None:
            active_start = i
        active_end = min(i + args.window, len(deltas))

print()
if active_start is not None:
    print(f"Recommended range (movement > {args.threshold}):")
    print(f"  --start-step {active_start}  --end-step {active_end}")
else:
    print("No significant movement detected.")
