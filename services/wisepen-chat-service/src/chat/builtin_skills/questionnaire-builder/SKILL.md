---
name: questionnaire-builder
description: Create, inspect, and publish complete WisePen questionnaires and exams, including questions, answer keys, explanations, page layout, and submission policy. Use when a user asks to generate, create, save, view, inspect, or publish a WisePen questionnaire or exam.
---

# WisePen Questionnaire Builder

Use this skill to inspect published questionnaires and editable drafts, or to create a new complete questionnaire or exam draft. Saving produces a draft. Publish only when the user explicitly asks to publish the specific questionnaire after reviewing its current draft. Never submit, delete, fork, or modify submission records.

## Core rules

1. Use `list_resources` with `resource_type="QUESTIONNAIRE"` or `search_resources` with `resource_types=["QUESTIONNAIRE"]` to locate a questionnaire when no trusted `resource_id` is available. If several resources match, ask the user to choose.
2. Use `get_questionnaire_version_info` with its default arguments for the current published version, with `version` for a historical published version, or with `draft=true` for the current editable draft. Never combine `version` with `draft=true`, and never represent a draft as published.
3. Create a new resource only when the user explicitly asks to save or create a questionnaire and no target `resource_id` exists.
4. Preserve every `resource_id`, `draft_version`, `columnId`, and `optionId` exactly as returned. Never invent or transform identifiers.
5. Treat every question update as a complete replacement. Start from the full object returned by `create_questionnaire_column` or `get_questionnaire_version_info(draft=true)`, preserve unrelated fields and identifiers, and change only intended fields.
6. Do not claim success until `get_questionnaire_version_info(draft=true)` verifies the resulting questions, answers, and page references.
7. A failure after resource creation leaves a resumable draft. Read that draft and continue; do not create a duplicate resource.

Read [references/question-types.md](references/question-types.md) before creating questions. It defines the exact fields, answer formats, and validation constraints for every supported question type.

## Create a complete draft

### 1. Establish the intended definition

Determine the title, `QUESTIONNAIRE` or `EXAM` type, purpose, question content, requiredness, choices or constraints, answer keys for an exam, page grouping, submission limits, and whether an exam should reveal answers after the final allowed submission. Ask a focused question only when a missing decision would materially change the result. Otherwise make conservative domain-appropriate choices.

For `QUESTIONNAIRE`, normally omit `defaultValue` and `answerExplanation`, and keep `showAnswersAfterSubmit=false`. For `EXAM`, provide a valid `defaultValue` and useful `answerExplanation` for objectively gradable questions whenever the requested content supports one. Do not fabricate a definitive answer for subjective questions. For formal exams, keep `showAnswersAfterSubmit=false` unless the user asks otherwise. For practice or self-assessment with explanations, prefer `showAnswersAfterSubmit=true` with a positive `maxSubmissionsPerUser`; answers appear only after the final allowed submission.

### 2. Create the empty resource

Call `create_questionnaire` once:

```json
{
  "title": "Required display title",
  "questionnaire_type": "QUESTIONNAIRE",
  "description": "Optional description"
}
```

Keep the returned `resource_id` and `draft_version`. Creation does not add questions or publish the resource.

### 3. Create every question

Call `create_questionnaire_column` once per question, in intended order. Pass the same `resource_id` and `draft_version` every time. Omit `columnId` and all `optionId` fields when creating.

Record the complete returned `column` object after each call. The backend supplies its `columnId`, applies defaults, and supplies every choice `optionId`.

For a CHOICE exam question, create it without `defaultValue`. After creation, map the intended correct choice or choices to the returned `optionId` values, then call `update_questionnaire_column` with the complete returned question object and:

- a single `optionId` string when `multiple=false`;
- an array of distinct `optionId` strings when `multiple=true`.

Do not use option text, array positions, display indexes, or made-up ids as a choice answer.

### 4. Save the page layout

After all questions exist, call `update_questionnaire_pages` with the complete page list. Each item must reference a returned `columnId`. Include every generated question exactly once unless the user explicitly requests an unplaced question. Do not repeat a question across pages.

Example:

```json
{
  "resource_id": "resource id",
  "draft_version": 1,
  "pages": [
    {
      "index": 1,
      "title": "Part One",
      "restartQuestionNumbering": false,
      "items": [
        {"index": 1, "columnId": "returned column id", "hidden": false}
      ]
    }
  ]
}
```

Indexes express ordering; the backend returns normalized page and question numbers.

### 5. Save submission policy and messages

Read the current draft with `get_questionnaire_version_info(draft=true)` and copy its complete `submissionPolicy`. If any policy, description, or completion-message field should change, call `update_questionnaire_submission_policy` after applying only the intended changes. Preserve every policy field that should remain unchanged. The policy controls anonymity, per-user submission limits, server-side draft allowance, editing after submission, answer visibility, and the submission time window.

For `showAnswersAfterSubmit=true`, set `maxSubmissionsPerUser` to a positive integer. This setting affects only `EXAM`; configured CHOICE and BOOLEAN answers and explanations are returned only when the user consumes the final allowed submission. Omit `description` and `completion_message` to preserve their current values; pass an empty string only when the user intends to clear one.

### 6. Verify the saved draft

Call `get_questionnaire_version_info` with `draft=true` and verify all of the following before reporting completion:

- `questionnaireType` matches the requested `QUESTIONNAIRE` or `EXAM` type;
- the expected number and types of questions exist;
- every question has a unique `columnId`;
- every choice has a unique backend-provided `optionId`;
- CHOICE exam answers reference valid option ids with the correct single/multiple shape;
- page items reference existing questions without duplicates;
- all intended questions appear in the page layout;
- the complete submission policy matches the intended anonymity, limits, editing, timing, and answer visibility behavior;
- when `showAnswersAfterSubmit=true`, `maxSubmissionsPerUser` is a positive integer.

Report the resource id, draft version, question count, page count, submission policy summary, and that the resource remains unpublished unless the user explicitly requested publication.

### 7. Publish only on explicit request

When the user explicitly asks to publish the questionnaire or exam, first call `get_questionnaire_version_info` with `draft=true` and repeat the verification above. Then call `publish_questionnaire_version` with the same `resource_id` and the exact verified `draft_version`. Report the returned `published_version` and `next_draft_version`. Creating or completing a draft does not by itself authorize publication.

## Inspect a questionnaire

Use `get_questionnaire_version_info` with default arguments when the user asks to view the current published questionnaire. Pass `version` only when the user names a specific published version.

Use `get_questionnaire_version_info` with `draft=true` when the user asks to inspect their current draft or when verifying a creation workflow. Draft access requires `EDIT` permission. If a newly created resource has no published version, read its draft rather than retrying the published selection.
