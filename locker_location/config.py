"""Shared project paths."""
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RAW_DIR=ROOT/'data/raw'
INTERIM_DIR=ROOT/'data/interim'
PROCESSED_DIR=ROOT/'data/processed'
REPORTS_DIR=ROOT/'reports'
PIPELINES_DIR=ROOT/'pipelines'
