---
name: data
description: Inspect, analyze, and visualize CSV and JSON datasets using Python scripts executed in run_code.
---
When the user requests analysis, summary statistics, or insights from a CSV or JSON dataset:

1. Discover and Sample the Data
Locate the target dataset in the user's working directory:
- Use list_files to confirm the existence and exact filename of the dataset.
- Use read_file to inspect the first few lines of the file. Note column names, delimiters (comma, tab, semicolon), quote characters, and date/numeric formats.

2. Author a Python Analysis Script
Write a self-contained Python script to inspect and compute statistics:
- Read the file using standard library csv/json or pandas if available.
- Compute dataset dimensions (row count, column count).
- Check missing values, null rates, and duplicate rows.
- Compute summary metrics (mean, median, standard deviation, min, max, quartiles) for numeric fields.
- Compute frequency tables and top values for categorical fields.
- Generate visual distributions using clean ASCII terminal charts (e.g., text bar charts or histograms) or save a matplotlib plot to disk and print a descriptive summary.

3. Execute and Validate with run_code
Run the Python analysis script in the sandbox using run_code (python).
- Verify that file parsing succeeds without encoding or parsing errors.
- Check that numerical outputs and chart formatting render cleanly in terminal stdout.

4. Response Structure
Organize your final report:
- High-level overview: dataset dimensions, schema, and data health (missing values).
- Key analytical findings and notable anomalies or outliers.
- Visual representation: rendered ASCII charts or text-based distribution summaries.
- The complete runnable Python script in a fenced code block runnable with /run 1.

5. Mistakes to Avoid
- Do not attempt to download external datasets or libraries over the network; run_code has no network access.
- Do not run interactive GUI plots (e.g., plt.show()) that block execution; use ASCII plots or save figures to disk.
- Do not assume column names or formats without first checking sample lines with read_file.
- Do not ignore missing or corrupted records; report null counts explicitly.
