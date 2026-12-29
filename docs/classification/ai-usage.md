# AI usage

[← Back to the README](../../README.md)

The **AI usage** page on the dashboard shows what the calls to Claude cost and did: "Claude cost" by
day, job, model and prompt version; each call's tokens, cost, response and thinking; and how good the
answers were (how often a result was unusable, and what the placement judge caught).

![AI usage: Claude's cost by day, job, model and prompt version](../images/ai-usage.png)

Failures are reported on Telegram, see [Failure alerts](failure-alerts.md).

## Classifier errors and taxonomy moves

A classification can look wrong for two reasons, and the page keeps them apart:

- **Classifier errors** are classifications you flagged as wrong from the Transactions page. Only a flag
  counts. A correction on its own does not, so tidying a category is not recorded as an error.
- **Taxonomy moves** are labels that changed when a subcategory was renamed, merged or deleted. The
  classifier did nothing wrong there.

Flag a classification before you correct it: a flag can only be set on the classifier's own label. Once a
payment has a manual label from you, the flag is refused.

## Models

Haiku 5.5 handles matching existing categories, the placement judge and the Ask agent. Sonnet 4.6
picks and suggests categories. The models were chosen by the accuracy evals (`agent_eval.py`,
`model_eval.py`).
