# Earn for Me AI — Google Colab Interactive Workbench Guide

## 1. Permitted Use Cases (Section 2.D)

The notebook [earn_for_me_colab.ipynb](file:///E:/Autonomous%20multiagent%20system/notebooks/earn_for_me_colab.ipynb) runs **only** interactive, bounded tasks through [ColabSessionRunner](file:///E:/Autonomous%20multiagent%20system/src/freelancing_agency/workers/colab_session.py):
- `skill_development`: Discover, build, and benchmark reusable skills in sandboxed runs.
- `practice_project`: Execute synthetic practice tasks clearly marked `DEMO / PRACTICE WORK`.
- `data_analysis`: Interactive Pandas/OpenPyXL spreadsheet analysis.
- `portfolio_sample`: Generate `DEMO PROJECT` portfolio packages & QA reports.
- `code_testing`: Run pytest verification suites interactively.
- `file_processing`: Permitted non-confidential spreadsheet/file transformations.

## 2. Usage Restrictions & Security

- **Never** run permanent web servers, remote desktops, unattended production loops, or browser keep-alive tricks inside free Colab (`assert_colab_task_allowed()` explicitly blocks `web_server`, `remote_desktop`, `persistent_worker`, `background_daemon`, `keep_alive`, `unattended_production`).
- **Never** hardcode secrets in notebook cells — use **Colab Secrets (`google.colab.userdata`)** or interactive `getpass()`.
- **Never** upload confidential paid client files into an unapproved cloud notebook.

## 3. The 9-Cell Interactive Workflow

1. **Environment setup** (`AGENCY_WORKER_ENV=colab`, `AGENCY_EXECUTION_MODE=FREE_FIRST`)
2. **Repository installation** (`git clone` + package install)
3. **Secure configuration** (`userdata` / env hydration + `build_context`)
4. **Selecting an approved task** (`runner.select_task(...)`)
5. **Running the task interactively** (`runner.run_selected_task()`)
6. **Validating the result** (`runner.validate_result()`)
7. **Exporting results** (`runner.export_results()` + Storage / `files.download`)
8. **Saving checkpoints** (`runner.save_checkpoint()`)
9. **Ending the session** (`runner.end_session()` — marks Colab worker `offline` cleanly)
