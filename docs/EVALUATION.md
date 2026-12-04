# Chatsift Evaluation Method

## Question Set Structure (20 Questions, 4 Groups)
1. **Group 1 — Easy Facts**: Direct questions answered in a single message or short thread.
2. **Group 2 — Corrected or Joined Answers**: Questions where a later message updates/corrects an earlier one, or where the answer spans multiple messages.
3. **Group 3 — Not in the Chat (Must Refuse)**: Questions whose answer is absent from the chat; the system must return `found=false` (`"I couldn't find this in the chat."`).
4. **Group 4 — Messy Phrasing & Hinglish**: Informal student phrasing, typos, or Hinglish queries.

## Manual Scoring (`score.py` & `evaluate.py`)
Each answer is scored **by hand** in `results_<mode>.csv` on a `0 / 1 / 2` scale:
- **2**: Completely accurate and well-cited (or honest refusal for Group 3).
- **1**: Partially right, missing a detail/correction, or weak citation.
- **0**: Wrong, hallucinated, or failed to refuse a Group 3 question.

Formulas:
- **Overall Accuracy**: `marks / 40 * 100` (for 20 questions, max 40 marks).
- **Group 3 Refusal %**: `(Group 3 marks / Group 3 max marks) * 100`.

## Retrieval-Only Metrics (`retrieval_eval.py`)
Without calling the answer generation model (zero generation quota), `retrieval_eval.py` uses `expected_message_ids` (semicolon-separated) in `questions.csv` to compute:
- **hit@k**: Fraction of questions where at least one expected message ID appears in the top-`k` retrieved chunks.
- **MRR (Mean Reciprocal Rank)**: Average of `1 / rank` of the first retrieved chunk containing an expected message ID (`0` if not in top-`k`).
- **Group 3 Refusal**: Measured from scored CSV `found=false` rate (or `evaluate.py` output).
