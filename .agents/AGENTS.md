# Project Directives for BasketWiseAI

- **Always Propose a Plan First**: Never modify code, configuration files, or database structures without first creating or updating the implementation plan (`implementation_plan.md`) and obtaining explicit user approval.
- **Maintain Determinism**: Always use deterministic code (calculations, configuration lookups) for totals and limits. Save LLM calls only for interpreting ambiguous natural language inputs or writing reports.
- **Maintain Separation of Concerns**: Keep API logic and state logic decoupled from workflow node logic.
