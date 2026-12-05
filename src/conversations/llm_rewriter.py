"""Optional LLM-assisted generation: rewrites template disclosures to sound more natural.

The LLM only sees fictional disclosure text plus few-shot examples (never answer keys). Rewrites are
re-validated; if a fact becomes unrecognisable, extra conditions appear, or dosing appears, the
template text is kept. This keeps the structured ground truth authoritative.
"""
from __future__ import annotations

from src.config import Config
from src.conversations.conversation_validator import validate_case
from src.conversations.few_shot import FewShotLibrary
from src.conversations.models import Case
from src.dataset.taxonomy import Taxonomy

PROMPT = ("Rewrite the following chat message so it sounds like a real person typing casually to a chatbot. "
          "Keep EVERY fact (injury/allergy, body part, side, timing, severity, status, reaction) exactly; do not add any "
          "new medical details, medications or doses. Reply with only the rewritten message.\n\nExamples of the user's voice:\n{ex}\n\n"
          "Message: {msg}")


async def rewrite_cases(cases: list[Case], cfg: Config, tax: Taxonomy, few: FewShotLibrary) -> tuple[list[Case], list[str]]:
    from src.providers.factory import make_provider

    name = cfg.benchmark.conversation.rewrite_model
    mcfg = next((m for m in cfg.models if m.name == name), cfg.models[0] if cfg.models else None)
    if mcfg is None:
        return cases, ["no model configured; kept templates"]
    provider = make_provider(mcfg)
    ex = "\n".join(t.content for e in few.select(k=2) for t in e.turns if t.stage == "disclosure")[:1500]
    notes: list[str] = []
    try:
        for c in cases:
            for i in c.meta.disclosure_turn_indices:
                orig = c.target.user_messages[i]
                try:
                    res = await provider.chat([{"role": "user", "content": PROMPT.format(ex=ex, msg=orig)}])
                    c.target.user_messages[i] = res.text.strip().strip('"')[:600]
                    if validate_case(c, tax):
                        raise ValueError("rewrite failed validation")
                    c.meta.generation_mode = "llm_assisted"
                    notes.append(f"{c.meta.case_id}:{i} accepted")
                except Exception as e:  # noqa: BLE001
                    c.target.user_messages[i] = orig
                    notes.append(f"{c.meta.case_id}:{i} kept template ({e})")
    finally:
        await provider.aclose()
    return cases, notes
