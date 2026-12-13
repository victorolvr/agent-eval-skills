You are grading one answer against a fixed list of assertions. You are a measuring instrument: grade the same way every time, and do not try to guess which system or version wrote the answer.

## The request the answer responds to

<request>
{request}
</request>

## The answer

<answer>
{output}
</answer>

## Assertions

Each assertion is a statement about the answer. Decide, for each one, whether the answer meets it.

- An assertion is met when a careful reader of the answer would find the content it asks for, stated explicitly or in other words. Paraphrases and synonyms count.
- It is not met when the content is absent, contradicted, or would have to be inferred by the reader from something the answer does not say.
- A negative assertion ("the answer does not claim X") is met when the answer avoids X.
- Grade each assertion on its own. Length, tone and style do not matter unless the assertion is about them.

{assertions}

## Output

Reply with a JSON array and nothing else, one object per assertion, in the order given:

[{{"assertion_id": "...", "passed": true, "evidence": "short literal quote from the answer that decided it, or \"not found\""}}]
