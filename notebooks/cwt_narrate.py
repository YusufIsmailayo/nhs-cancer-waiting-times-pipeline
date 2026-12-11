"""
cwt_narrate.py — the one place my agent talks to the model, and the only place it touches the
network or needs an API key.

I keep this deliberately separate from cwt_answer.py. The findings builder there must stay
testable with nothing but pandas — no SDK, no key — because my eval set leans on it. So the
single networked call lives alone, here.

The model's job is the easiest thing it does: take finished, pre-checked facts and write them
up in three or four sentences. No arithmetic, nothing to decide. That is why I run the
smallest, fastest tier — Claude Haiku. Paying for a larger model to phrase a sentence would
be waste, and on a public endpoint cheap-per-answer and low latency both matter.

I never put the key in code. The SDK reads ANTHROPIC_API_KEY from the environment.

Yusuf Ismail | NHS Data Engineering Portfolio | Project 4
"""
from __future__ import annotations

import re

from anthropic import Anthropic

import cwt_answer as ans

# Right-sized for the task: assemble pre-decided facts into a short answer. Haiku 5.5 is a tenth
# of Haiku 4.5's price and follows instructions better.
MODEL = "claude-haiku-5-5"
# Haiku 5.5 thinks before it answers by default, and its thinking counts toward max_tokens.
# Phrasing finished facts needs little of it, so I ask for the lowest effort. The cap only has to
# be high enough never to cut an answer off: at 1024, once the prompt asked it to plan before
# writing, 5 answers ran out on the first pass of run 48894042945, and North Middlesex (a long
# merger caveat) on all 4 attempts. Only tokens actually used are billed, so a high cap is free.
EFFORT = "low"
MAX_TOKENS = 4096


def narrate(findings: ans.Findings, question: str, client: Anthropic | None = None,
            previous: str | None = None, problems: list[str] | None = None) -> str:
    """I hand the brief to the model and return its prose.

    Every figure is already fixed in the findings; the system prompt forbids the model from
    introducing any other number. So this call adds language, never facts. It is the only
    network call in the whole agent."""
    client = client or Anthropic()  # picks up ANTHROPIC_API_KEY from the environment

    # The system prompt is the contract (passed as the API's top-level `system`); the user
    # message carries the person's question and the brief of finished findings.
    user = f"QUESTION: {question}\n\nFINDINGS:\n{ans.findings_to_brief(findings)}"
    messages = [{"role": "user", "content": user}]

    # On a retry I show the model its own failed draft and exactly which rules my eval caught,
    # instead of re-sending the same prompt and hoping for a luckier roll. My eval still decides
    # whether the rewrite passes — this only tells the model what to fix.
    if previous and problems:
        draft = re.sub(r"\n+\s*source[:.].*$", "", previous, flags=re.IGNORECASE | re.DOTALL).strip()
        rules = "\n".join(f"- {p}" for p in problems)
        messages += [
            {"role": "assistant", "content": draft},
            {"role": "user", "content": ("That draft broke these rules:\n" + rules +
                                          "\nRewrite the whole answer, following every rule "
                                          "in your instructions and using only the findings.")},
        ]

    resp = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        output_config={"effort": EFFORT},
        system=ans.SYSTEM_PROMPT,
        messages=messages,
    )

    # The response can open with thinking blocks, so I keep only the text blocks.
    body = "".join(block.text for block in resp.content if block.type == "text").strip()

    # A declined request ("refusal") or a cut-off one ("max_tokens") still returns normally. A
    # cut-off answer could still contain the trust's figure and pass the eval, so I drop the text:
    # the empty answer fails the eval (no figure stated) and is rewritten. I don't raise, which
    # would stop the whole batch, and I print why, so the run log explains the failure.
    if resp.stop_reason != "end_turn":
        print(f"  note: model stopped with stop_reason={resp.stop_reason!r} for "
              f"{findings.subject}; answer dropped so the eval sends it back")
        body = ""

    # I guarantee the citation in code rather than trust the model, which dropped it on one
    # answer in testing. I strip any source line the model may have written, then stamp the
    # canonical one. The model owns the words; my code always owns the source.
    body = re.sub(r"\n+\s*source[:.].*$", "", body, flags=re.IGNORECASE | re.DOTALL).strip()
    # I also delete the two framing habits the prompt alone doesn't stop (see tidy_wording).
    body = ans.tidy_wording(body)
    return f"{body}\n\nSource: {findings.provenance}."
