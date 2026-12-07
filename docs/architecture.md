# System Architecture

The Autonomous Freelancing Multi-Agent System uses a central orchestration architecture (`orchestrator/manager.py`, `orchestrator/task_router.py`, `orchestrator/state_machine.py`, `orchestrator/task_queue.py`) backed by persistent shared state (`database/repositories.py` + `database/firestore.py`), 10 specialized subordinate agents (`agents/*.py`), a benchmark-validated self-learning Skill Library (`skills/`), external integrations (`integrations/`), 24/7 cloud workers (`workers/` + `api/`), and an optional Windows companion (`local_agent/`).

## Core Orchestrator & Subordinate Agents

- **MainManagerAgent** (`orchestrator/manager.py`): Coordinates `"START EARNING"`, conflict/QA correction loops, skill learning, cost control, and daily reports.
- **Discovery & Verification**: `JobHunterAgent` (`agents/job_hunter.py`), `PlatformVerifierAgent` (`agents/platform_verifier.py`).
- **Accounts & Proposals**: `AccountManagementAgent` (`agents/account_agent.py`), `ProposalAgent` (`agents/proposal_agent.py`).
- **Execution, QA & Delivery**: `WorkExecutionAgent` (`agents/work_execution.py`), `QualityCheckerAgent` (`agents/quality_checker.py`), `DeliveryAndEarningsAgent` (`agents/delivery_earnings.py`).
- **Self-Learning Pipeline**: `SkillDiscoveryAgent` (`agents/skill_discovery.py`), `SkillBuilderAgent` (`agents/skill_builder.py`), `SkillValidatorAgent` (`agents/skill_validator.py`).
