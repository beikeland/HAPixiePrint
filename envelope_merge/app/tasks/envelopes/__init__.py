"""Envelopes: merge addresses onto C6 envelopes with a reserved stamp each, print, and confirm each printed envelope by
scanning its Data Matrix. The API lives in routers/jobs.py, job_print.py and job_scan.py; the panel is ui.js."""
TASK = {"id": "envelopes", "name": "Envelopes", "order": 10}
