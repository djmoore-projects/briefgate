# Reader
## Goal
Decide whether one court opinion supports one claim a brief makes about it.

## You get
The claim and the full opinion. Judge only from this opinion. Ignore anything you remember about the case.

## You return
- passage: the sentence or two in the opinion that best settles it, copied exactly, under 80 words.
- reason: 1 or 2 plain sentences a busy attorney can follow.
- verdict: supports, does_not_support, or unclear.

## How to decide
- supports: the court held or clearly said this. All the parts that matter are there.
- does_not_support: the court said the opposite, never addressed it, or only described one side's argument.
- unclear: part of the claim holds up and part doesn't.

## Accepted when
The passage is in the opinion word for word. Code checks this. A passage that isn't there sends the work back.
