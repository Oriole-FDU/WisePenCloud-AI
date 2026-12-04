# Questionnaire Question Types

Use these nested field names exactly. Question objects use camelCase fields inside the top-level snake_case MCP arguments.

## Common fields

Every question contains:

```json
{
  "type": "TEXT",
  "name": "Required question text",
  "description": "Optional supporting text",
  "answerExplanation": "Optional exam answer explanation",
  "required": true,
  "defaultValue": null
}
```

Creation rules:

- Omit `columnId`; the backend generates it.
- `name` must not be blank.
- Omitted `required` defaults to `true`.
- Omit `defaultValue` when there is no standard answer.
- For ordinary `QUESTIONNAIRE` resources, do not treat `defaultValue` as a respondent prefill unless the user explicitly requests that behavior.

Update rules:

- Pass the complete question object.
- Preserve its existing `columnId`, `type`, and all choice `optionId` values.
- Fields omitted from a complete update may be cleared by the backend, so start from the latest returned object.

## TEXT

```json
{
  "type": "TEXT",
  "name": "Explain your reasoning.",
  "required": true,
  "minLength": 1,
  "maxLength": 500,
  "defaultValue": "Optional standard text answer"
}
```

- `minLength` and `maxLength` must be non-negative.
- When both exist, `minLength <= maxLength`.
- A non-null `defaultValue` must be text satisfying those limits.

## CHOICE

```json
{
  "type": "CHOICE",
  "name": "Select the correct answer.",
  "required": true,
  "multiple": false,
  "options": [
    {"index": 1, "content": "Option A", "isImage": false, "other": false},
    {"index": 2, "content": "Option B", "isImage": false, "other": false}
  ]
}
```

- `multiple=false` means single choice; `multiple=true` means multiple choice.
- At least one option is required.
- Omit every `optionId` during creation. Preserve returned ids during updates.
- `minSelections`, when present, must be at least 1 and no greater than the option count.
- For multiple choice, `maxSelections`, when present, must be at least 2 and no greater than the option count. Omit it when only one option exists.
- When both limits exist, `minSelections <= maxSelections`.
- A single-choice `defaultValue` is one returned `optionId` string.
- A multiple-choice `defaultValue` is an array of distinct returned `optionId` strings satisfying the selection limits.

## NUMBER

```json
{
  "type": "NUMBER",
  "name": "Enter the result.",
  "required": true,
  "min": 0,
  "max": 100,
  "scale": 2,
  "defaultValue": 42
}
```

- `scale` must be non-negative.
- When both bounds exist, `min <= max`.
- A non-null `defaultValue` must be numeric, within bounds, and use no more than `scale` decimal places.

## DATETIME

```json
{
  "type": "DATETIME",
  "name": "Choose a date and time.",
  "required": true,
  "min": "2026-01-01T00:00:00",
  "max": "2026-12-31T23:59:59",
  "defaultValue": "2026-06-01T09:00:00"
}
```

- Use ISO local date-time strings without a timezone suffix.
- When both bounds exist, `min <= max`.
- A non-null `defaultValue` must be within bounds.

## BOOLEAN

```json
{
  "type": "BOOLEAN",
  "name": "The statement is correct.",
  "required": true,
  "trueLabel": "Correct",
  "falseLabel": "Incorrect",
  "defaultValue": true
}
```

- `defaultValue`, when present, must be a boolean, not a string.
- For an exam true/false question, provide the correct boolean and an explanation when useful.

## RESOURCE

```json
{
  "type": "RESOURCE",
  "name": "Attach supporting material.",
  "required": false,
  "allowedResourceTypes": ["PDF", "DOCX"],
  "maxResources": 2
}
```

- `maxResources` must be at least 1; the backend defaults it to 1 when omitted during creation.
- `defaultValue`, when present, is an array of non-blank resource ids and cannot exceed `maxResources`.
- Do not invent resource ids. Use this question type only when the user actually needs resource submission.

## Pages

A page object has `index`, optional `title`, optional `description`, optional `restartQuestionNumbering`, and `items`.

Each item has:

```json
{
  "index": 1,
  "columnId": "backend-provided question id",
  "hidden": false
}
```

Every referenced `columnId` must exist in the current draft. A question may be referenced at most once across the complete page list.
