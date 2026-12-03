# CSE 412 Team 19 Phase 2

PostgreSQL database for the Two-Stage Cascade Mini-Fab dataset, with a Streamlit chat agent that answers natural-language questions about it.

This project loads the Two-Stage Cascade Mini-Fab simulation dataset (18 experiments, 7,706 trajectories, 3,235,437 observations) from the unmodified course archive into eight PostgreSQL tables. The importer checks a SHA-256 of the dataset CSVs before reading anything, and separate scripts then confirm that the database matches the original CSV data cell for cell.

## Table of Contents

- [Background](#background)
- [Install](#install)
- [Usage](#usage)
- [Agent app](#agent-app)
- [Repository layout](#repository-layout)
- [Dataset and sharing](#dataset-and-sharing)
- [Maintainers](#maintainers)
- [Contributing](#contributing)
- [License](#license)

## Background

The data is the Two-Stage Cascade Mini-Fab dataset provided by the Arizona Center for Integrative Modeling & Simulation (ACIMS) for research and teaching. The schema follows the Entity-Relationship (ER) diagram from Team 19's Phase 1 work. See [Dataset and sharing](#dataset-and-sharing) for the data policy.

## Install

### Dependencies

- PostgreSQL 15 or later, with `psql`. Your PostgreSQL account needs permission to create a database.
- [uv](https://docs.astral.sh/uv/getting-started/installation/). `uv` creates the project environment (`.venv`) with the Python version pinned in `.python-version`. The data scripts use only the standard library; the agent app also uses Streamlit, psycopg and google-genai, which `uv sync` installs.
- The course archive, `CSE_412_Semiconductor_Fabrication_Factory-<timestamp>-001.zip`, from the course materials.
- For the agent app only: a free Gemini API key from [Google AI Studio](https://aistudio.google.com/).

These commands use a macOS/Linux terminal. Tested on macOS with PostgreSQL 15.19.

### Steps

Clone the repository and open its folder. Run all commands from this folder.

```bash
git clone https://github.com/YichenZeng221/cse412_Phase2.git
cd cse412_Phase2
```

Create and activate the Python environment. `uv sync` downloads the pinned Python if it is missing. Activate the environment in every new terminal before the steps below; the import runs `python3 data/prepare_data.py ...` through `psql`, so it must run in a terminal where the environment is active.

```bash
uv sync
source .venv/bin/activate
```

Check your tools and connection:

```bash
psql --version
uv --version
pg_isready
psql -X -d postgres -c 'SELECT current_user;'
```

If needed, set your connection first. Both the SQL commands and the Python verifier use these settings:

```bash
export PGHOST=localhost
export PGPORT=5432
export PGUSER=your_postgres_username
```

Put the course archive in `data/`. Any file name starting with `CSE_412_Semiconductor_Fabrication_Factory` works; to use a different path, set `TWOSTAGE_ARCHIVE=/path/to/archive.zip`. Keep the ZIP unchanged: the importer reads it directly and stops with a checksum error if the dataset CSVs inside differ (the other files in the archive are ignored).

Create the database, tables, and data **once**. These commands create `cse412_team19`, create its eight tables, and import the dataset:

```bash
psql -X -v ON_ERROR_STOP=1 -d postgres -f sql/00_create_database.sql
psql -X -v ON_ERROR_STOP=1 -d cse412_team19 -f sql/01_schema.sql
psql -X -v ON_ERROR_STOP=1 -d cse412_team19 -f sql/02_import.sql
```

If the tables are already populated, go straight to [Usage](#usage). Repeating the schema or import step stops with an error.

## Usage

### Validate

Check tables, row counts, keys, and constraints:

```bash
psql -X -v ON_ERROR_STOP=1 -d cse412_team19 -f sql/04_validate.sql
```

Expected: the last line starts with `PASS: all validation assertions completed`.

### Verify against the source data

Compare every imported observation with the original CSV data. This reads the full dataset, so it takes a while.

```bash
python3 data/verify_data.py cse412_team19
```

Expected: `sha256_match: true`, 7,706 trajectories, and 3,235,437 source and database observations.

| Table | Rows |
|---|---:|
| experiment | 18 |
| component | 28 |
| stage | 2 |
| machine | 12 |
| segment | 6 |
| transducer | 7 |
| trajectory | 7,706 |
| observation | 3,235,437 |

### Manual demo

Open the console:

```bash
psql -X -d cse412_team19
```

Run one statement at a time and pause after each result. To run the same demonstration as one script, use `psql -X -d cse412_team19 -f sql/03_demo.sql`.

#### Show tables and data

```text
\pset pager off
\dt public.*
\d public.trajectory
\d public.observation
```

```sql
SELECT * FROM public.experiment ORDER BY experiment_id;
SELECT * FROM public.component ORDER BY component_id;
SELECT * FROM public.stage ORDER BY stage_id;
SELECT * FROM public.machine ORDER BY component_id;
SELECT * FROM public.segment ORDER BY component_id;
SELECT * FROM public.transducer ORDER BY component_id;
SELECT * FROM public.trajectory ORDER BY trajectory_id LIMIT 5;
SELECT * FROM public.observation ORDER BY observation_id LIMIT 5;
```

#### INSERT

Start a transaction so the demo rows can be rolled back:

```sql
BEGIN;
```

```sql
INSERT INTO public.experiment
    (experiment_id, experiment_code, pa_count, pb_count, tw_count, simulation_steps)
VALUES (190000001, 'DEMO-TEAM19', 6, 6, 0, NULL)
RETURNING experiment_id, experiment_code, pa_count, pb_count, tw_count;
```

Expected: `INSERT 0 1`, with `tw_count = 0`.

#### UPDATE

```sql
UPDATE public.experiment
SET tw_count = 3
WHERE experiment_id = 190000001 AND experiment_code = 'DEMO-TEAM19'
RETURNING experiment_id, experiment_code, pa_count, pb_count, tw_count;
```

Expected: `UPDATE 1`, with `tw_count = 3`.

#### DELETE

```sql
DELETE FROM public.experiment
WHERE experiment_id = 190000001 AND experiment_code = 'DEMO-TEAM19'
RETURNING experiment_id, experiment_code, pa_count, pb_count, tw_count;
```

Expected: `DELETE 1`.

End the demo transaction:

```sql
ROLLBACK;
```

Check that the original 18 experiments remain and no demo row is left:

```sql
SELECT count(*) AS original_experiments,
       count(*) FILTER (WHERE experiment_code = 'DEMO-TEAM19') AS remaining_demo_rows
FROM public.experiment;
```

Expected: `18` and `0`.

#### SELECT 1

Show the first eight positive throughput states for experiment `6-6-0-508`:

```sql
SELECT e.experiment_code, c.component_name, t.variable_name,
       o.logical_time, round(o.value::NUMERIC, 6) AS throughput
FROM public.experiment e
JOIN public.trajectory t ON t.experiment_id = e.experiment_id
JOIN public.component c ON c.component_id = t.component_id
JOIN public.observation o ON o.trajectory_id = t.trajectory_id
WHERE e.experiment_code = '6-6-0-508'
  AND c.component_name = 'tr'
  AND t.variable_name = 'compute_Thru'
  AND t.trajectory_type = 'numeric'
  AND o.logical_time IS NOT NULL
  AND CASE WHEN t.trajectory_type = 'numeric'
           THEN o.value::NUMERIC > 0 ELSE false END
ORDER BY o.logical_time, o.observation_id
LIMIT 8;
```

Expected: 8 rows. The first throughput is `0.000449` at time `2218.877399171162`.

#### SELECT 2

Compare the last recorded throughput and average turnaround across all experiments:

```sql
WITH last_state AS (
    SELECT DISTINCT ON (e.experiment_id, t.variable_name)
           e.experiment_id, e.experiment_code, e.pa_count, e.pb_count, e.tw_count,
           t.variable_name, o.value::NUMERIC AS metric
    FROM public.experiment e
    JOIN public.trajectory t ON t.experiment_id = e.experiment_id
    JOIN public.component c ON c.component_id = t.component_id
    JOIN public.observation o ON o.trajectory_id = t.trajectory_id
    WHERE c.component_name = 'tr'
      AND t.variable_name IN ('compute_Thru', 'compute_TA')
      AND t.trajectory_type = 'numeric'
      AND o.logical_time IS NOT NULL
    ORDER BY e.experiment_id, t.variable_name,
             o.logical_time DESC, o.observation_id DESC
)
SELECT experiment_code, pa_count + pb_count + tw_count AS configured_lots,
       round(max(metric) FILTER (WHERE variable_name = 'compute_Thru'), 6) AS final_throughput,
       round(max(metric) FILTER (WHERE variable_name = 'compute_TA'), 3) AS final_avg_turnaround
FROM last_state
GROUP BY experiment_id, experiment_code, pa_count, pb_count, tw_count
ORDER BY experiment_id;
```

Expected: 18 rows. For `6-6-0-508`, throughput is `0.000526` and average turnaround is `2785.980`.

Exit with `\q`. If an input goes wrong, press **Control+C**, run `ROLLBACK;`, then start the INSERT/UPDATE/DELETE demo again from `BEGIN;`.

## Agent app

A Streamlit chat app lets you ask questions in plain language, such as "Find the bottleneck machines in E001". Gemini (through the `google-genai` SDK, free tier) decides which tool to call, Python runs it against PostgreSQL, and Gemini writes the answer from the JSON result. The model never touches the database directly.

| Tool | Input | What it does |
|---|---|---|
| `get_database_schema` | optional table name | Returns tables, columns, types, keys, approximate row counts, and notes on how the data is stored. |
| `execute_sql` | one SQL query | Runs a single read-only `SELECT` (or `WITH ... SELECT`) and returns up to 200 rows as JSON. |
| `get_bottleneck_machines` | experiment ID or code, and `throughput` or `turnaround` | Ranks the machines of one experiment. Lowest throughput or highest turnaround is the bottleneck. Machines that received no work are listed as unused, and machines whose metrics are missing are flagged. |

An experiment can be given as its code (for example `0-6-0-235`), its numeric `experiment_id`, or `E001` (which means `experiment_id` 1).

### Run the app

Complete [Install](#install) first so the database is created and loaded.

Create the read-only database role once. Use a password of your choice, and run this as a PostgreSQL user that can create roles:

```bash
psql -X -d cse412_team19 -v agent_password='choose-a-password' -f sql/05_readonly_role.sql
```

Create your `.env` from the template and fill in the three values. Use the same password as above. `.env` is ignored by git, so do not commit it.

```bash
cp .env.example .env
```

```text
GEMINI_API_KEY=your-key-from-google-ai-studio
PGUSER=agent_ro
PGPASSWORD=choose-a-password
```

Optional settings in `.env`: `PGHOST`, `PGPORT`, `PGDATABASE` (defaults: `localhost`, `5432`, `cse412_team19`) and `GEMINI_MODEL` (overrides the default model in `app/agent.py`). Variables already exported in your shell take priority over `.env`.

Start the app from the repository root, because Streamlit reads `.streamlit/config.toml` from the folder it is launched in:

```bash
uv run streamlit run app/streamlit_app.py
```

It opens at <http://localhost:8501>. Click **Test database** in the sidebar; the status card should show "Connected".

### Safeguards

- The app connects only as `agent_ro`, a role with `SELECT` only. Its sessions are read-only with a 15 second statement timeout.
- `execute_sql` also rejects anything other than a single `SELECT`, and wraps every query in a 200-row limit.
- Failed requests (model overloaded, rate limit, invalid key) show an error card with a Retry button and copyable technical details. Temporary 500, 503 and 504 errors are retried automatically before the card appears.

### Notes on the data

These facts come from the dataset and shape what the agent can answer:

- Per-machine throughput and turnaround exist only in the transducer components (`trd1`, `trd2`, `tri1`, `tri2`, `trl1`, `trl2`), as the `Thruput*` and `TurnAround*` variables. The machine files contain no such metrics.
- `observation.value` is text. Summary values look like `{ 0.00685 }`, and some numeric values are `Infinity`. The schema notes tell the agent how to parse them.
- `12-18-6-1541` has no `trd1` file, so machines `a1` and `b1` have no metrics there. `6-6-0-508` has no `ee2` file.
- The first observation of a trajectory has a `NULL` logical time. Order with `ORDER BY logical_time NULLS FIRST, observation_id`.
- `stage.component_id` and `experiment.simulation_steps` are intentionally left `NULL`; the import is a faithful copy of the archive.

### Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| "password authentication failed" | `PGPASSWORD` in `.env` differs from the password given to `05_readonly_role.sql`. Run the SQL file again with the right one. |
| "connection refused" | PostgreSQL is not running, or `PGHOST` or `PGPORT` is wrong. |
| "GEMINI_API_KEY is not set" | `.env` is missing, is not in the repository root, or the key line is empty. |
| Model not found | The model name is not available to your key. Set `GEMINI_MODEL` in `.env`. |
| Rate limit or "model overloaded" | Free-tier limits or a busy model. Wait a moment and press Retry. |

## Repository layout

| Path | Purpose |
|---|---|
| [`sql/00_create_database.sql`](sql/00_create_database.sql) | Creates the `cse412_team19` database if it is missing. |
| [`sql/01_schema.sql`](sql/01_schema.sql) | Creates the eight tables, constraints, and indexes. |
| [`sql/02_import.sql`](sql/02_import.sql) | Imports each table from `data/prepare_data.py` and advances the identity sequences past the imported IDs. |
| [`sql/03_demo.sql`](sql/03_demo.sql) | Scripted version of the manual demo. |
| [`sql/04_validate.sql`](sql/04_validate.sql) | Checks row counts, keys, constraints, and data invariants. |
| [`data/twostage.py`](data/twostage.py) | Shared reader for the course archive: checksum, ID assignment, and CSV parsing. |
| [`data/prepare_data.py`](data/prepare_data.py) | Exports each table as CSV for `\copy`; the `audit` argument prints a JSON audit of the archive. |
| [`data/verify_data.py`](data/verify_data.py) | Compares the database with the original CSV data. |
| [`sql/05_readonly_role.sql`](sql/05_readonly_role.sql) | Creates the read-only `agent_ro` role used by the app. Takes the password as `-v agent_password=...`. |
| [`app/streamlit_app.py`](app/streamlit_app.py) | Streamlit chat interface: welcome screen, conversation, working status, and error cards. |
| [`app/agent.py`](app/agent.py) | Gemini function-calling loop, system prompt, retries, and error messages. |
| [`app/tools.py`](app/tools.py) | The three tools and the read-only database connection. |
| [`app/ui.py`](app/ui.py) | Styling: theme colors, fonts, and card layouts. |
| [`.streamlit/config.toml`](.streamlit/config.toml) | Light and dark theme settings. |
| [`.env.example`](.env.example) | Template for `.env` (Gemini key and agent database login, no secrets). |
| [`pyproject.toml`](pyproject.toml), [`uv.lock`](uv.lock), [`.python-version`](.python-version) | `uv` project configuration. |

## Dataset and sharing

This repository contains the code and Team 19's proposal and ER diagram. The original dataset and reports containing its results are excluded by `.gitignore`. Each teammate adds the course archive to `data/` as described in [Install](#install). Before committing, confirm with `git status` that the archive does not appear as an untracked file. The same applies to `.env`, which holds your API key and database password and must stay out of git.

The dataset is provided for course/research use and has redistribution restrictions. See the [official dataset folder and data policy](https://sourceforge.net/projects/devs-suitesim/files/Dataset/MiniFab%20Cascade%20Two-Stage%20Factory/).

This data is provided by the Arizona Center for Integrative Modeling & Simulation for research and teaching purposes.

## Maintainers

TODO: list the Team 19 maintainers, each with one way to contact them (a GitHub link or email).
