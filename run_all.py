"""Reproduce every number and figure on the webpage with one command:

    python run_all.py

Runs crime_regression.py for all six scenarios, then compare_scenarios.py and
build_webpage.py. Stops at the first step that fails.
"""
import subprocess
import sys
import time

STEPS = [
    ["crime_regression.py", "--scope", "all", "--keep-gap"],
    ["crime_regression.py", "--scope", "crimes", "--keep-gap"],
    ["crime_regression.py", "--scope", "shootings", "--keep-gap"],
    ["crime_regression.py", "--scope", "all"],
    ["crime_regression.py", "--scope", "crimes"],
    ["crime_regression.py", "--scope", "shootings"],
    ["compare_scenarios.py"],
    ["build_webpage.py"],
]

start = time.time()
for i, step in enumerate(STEPS, 1):
    print(f"\n[{i}/{len(STEPS)}] python {' '.join(step)}", flush=True)
    if subprocess.run([sys.executable, *step]).returncode != 0:
        sys.exit(f"Step failed: python {' '.join(step)}")
print(f"\nDone in {time.time() - start:.0f} s. Open docs/index.html to view the webpage.")
