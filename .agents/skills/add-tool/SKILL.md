---
name: add-tool
description: Add or implement a calculation tool in backend/app/tools/ (electricity, subsidy, routing, rent math). Use whenever an agent needs a number computed.
---

# Add a calculation tool

Rule: the LLM never does arithmetic. It calls a tool; the tool is a tested pure function.

1. **Write tests first** in `backend/tests/test_<tool>.py`.
   - Use known answers from an official source (e.g. 台電電費試算器) and cite it in a comment.
   - Cover: normal case, boundary (tier edges, 0), invalid input.
2. **Implement** in `backend/app/tools/<tool>.py`.
   - Pure function: no I/O, no LLM, no globals mutated. Inputs/outputs typed; return a `@dataclass` for multi-value results.
   - Units in names or docstrings (元, 度, 分鐘). Constants (rates, tiers) at module top with source + date in a comment.
   - External data (Maps, DB) goes in a separate function or `RentalRepository`, not inside the math.
3. **Verify**: `uv run pytest tests/test_<tool>.py` then `uv run ruff check . && uv run ruff format .`
4. **Expose to agents** only after tests pass: wrap with `langchain_core.tools.tool` and write a docstring the LLM can read (what, inputs with units, output).
5. If the result must be stored in graph state, see the `state.py` rule in `AGENTS.md` before adding fields.

Reference skeleton: `backend/app/tools/electricity.py` + `backend/tests/test_electricity.py`.
