# Self-Learning Skill Library

1. **Skill Discovery** (`agents/skill_discovery.py`): Evaluates 15 freelance categories (`excel_automation`, `data_entry`, `data_cleaning`, `pdf_to_excel`, `web_research`, `web_scraping`, `document_formatting`, `word_google_docs`, `powerpoint_presentations`, `data_analysis`, `product_listing_management`, `image_processing`, `python_automation`, `research_and_reporting`, `virtual_assistant`).
2. **Skill Builder** (`agents/skill_builder.py`): Builds versioned `skill.py`, practice dataset, `test_skill.py`, `SKILL.md`, and `manifest.json` (`untested` / `pending_validation`).
3. **Skill Validator** (`agents/skill_validator.py` + `skills/sandbox.py`): Runs `pytest` in a subprocess plus sample execution and only approves skills meeting `skill_benchmark_min_accuracy`.
4. **Dynamic Execution** (`skills/loader.py` + `agents/work_execution.py`): Loads only validated, approved skills and supports multi-skill chaining.
