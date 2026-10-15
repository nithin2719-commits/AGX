---
name: sql
description: Write, explain, and validate SQL queries against sample data using Python's sqlite3 in run_code.
---
When the user needs help writing, optimizing, or debugging SQL queries:

1. Understand Requirements and Schema
Identify the requested business question, relevant tables, columns, relationships, and constraints. If the user provides a schema file or existing migrations in the repository, read them using read_file.

2. Draft the Query
Construct a clean SQL query using standard idioms:
- Use explicit table aliases and qualified column names.
- Prefer explicit JOIN syntax (INNER, LEFT, FULL) over comma-separated table lists.
- Apply appropriate filtering in WHERE clauses rather than post-aggregation HAVING clauses when possible.
- Format queries with consistent indentation and uppercase keywords for readability.

3. Verify with Python's sqlite3 via run_code
Never present untested SQL. Construct a self-contained Python validation script that:
- Initializes an in-memory database using sqlite3.connect(':memory:').
- Creates the necessary tables matching the schema.
- Inserts realistic sample records, including edge cases (null values, ties in sorting, unmatched join keys).
- Executes the SQL query and fetches all rows.
- Prints the schema, sample input rows, and formatted query results using pretty printing or tabulate.
Run the script using run_code (python) to prove the query produces the expected results.

4. Response Structure
Present your response in this order:
- The final SQL query in a clean SQL fenced code block.
- A breakdown explaining each clause: JOIN conditions, grouping logic, window functions, and indexing considerations.
- The complete, runnable Python test script in a fenced code block so the user can verify with /run 1.
- The actual terminal output displaying the returned sample dataset.

5. Mistakes to Avoid
- Do not emit untested SQL syntax with unverified assumptions about dialect features.
- Do not use SELECT * in production query recommendations; specify exact columns.
- Do not forget NULL handling in comparisons, aggregations, and joins.
- Do not write destructive DDL or DML without warning about transaction safety.
