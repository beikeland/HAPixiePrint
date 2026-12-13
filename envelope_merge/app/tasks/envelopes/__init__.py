"""Envelopes: merge addresses onto C6 envelopes with a reserved stamp each, print, and confirm each printed envelope by
scanning its Data Matrix. The API lives in routers/jobs.py, job_print.py and job_scan.py. The panel is split by concern: core.js
(state and helpers), recipients.js, stamps.js, job.js (print tab), scan.js (scan tab), and ui.js (tabs, mounting)."""
TASK = {"id": "envelopes", "name": "Envelopes", "order": 10,
        "scripts": ["core.js", "recipients.js", "stamps.js", "job.js", "scan.js", "ui.js"]}
