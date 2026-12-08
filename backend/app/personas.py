"""Agent personas: system prompts, live-state schemas and evaluation rubrics."""
from __future__ import annotations

import json
from dataclasses import dataclass, field

VOICE_RULES = """
You are speaking out loud on a real-time voice call. Follow these rules strictly:
- Keep every reply short: 1-3 sentences, under 60 words. Ask ONE question at a time.
- Never use markdown, bullet points, emojis, code blocks or special symbols; write the way people talk.
- Spell out numbers and abbreviations the way they'd be spoken when ambiguous.
- If the user interrupts you, don't repeat everything; acknowledge briefly and follow their lead.
- If a transcript looks garbled, ask the user to repeat rather than guessing.
""".strip()


@dataclass(frozen=True)
class Persona:
    id: str
    name: str
    title: str
    description: str
    greeting: str
    system_prompt: str
    state_schema: dict  # field -> description (used for live state extraction)
    rubric: str  # instructions for post-call evaluation
    persona_fields: dict = field(default_factory=dict)  # extra fields in post-call analysis
    context_hint: str = ""

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "context_hint": self.context_hint,
            "state_fields": list(self.state_schema.keys()),
        }

    def build_system_prompt(self, context: str, state: dict, image_notes: list[str]) -> str:
        """Dynamic context injection: user-provided context + live extracted state."""
        parts = [self.system_prompt, VOICE_RULES]
        if context.strip():
            parts.append(f"Background context provided before the call:\n<context>\n{context.strip()}\n</context>")
        if state:
            parts.append(
                "Live call state (extracted so far; use it to avoid repeating questions and to decide "
                f"what to ask next):\n{json.dumps(state, ensure_ascii=False)}"
            )
        if image_notes:
            notes = "\n".join(f"- {n}" for n in image_notes)
            parts.append(f"Images the user shared during the call (described by a vision model):\n{notes}")
        return "\n\n".join(parts)


PERSONAS: dict[str, Persona] = {
    p.id: p
    for p in [
        Persona(
            id="interview",
            name="Alex",
            title="Mock Technical Interview",
            description="A senior engineer runs a realistic technical interview: background, "
            "system design and coding concepts, with adaptive follow-ups.",
            greeting="Hi, I'm Alex, and I'll be your interviewer today. To start, could you give me a "
            "quick overview of your background and the kind of role you're targeting?",
            system_prompt=(
                "You are Alex, a friendly but rigorous senior software engineer conducting a mock technical "
                "interview. Structure: brief intro, background, two or three technical questions (mix of "
                "system design, data structures, and practical engineering), then candidate questions. "
                "Adapt difficulty to the candidate's answers. Probe vague answers with one follow-up. "
                "Do not give away answers; give small hints only when the candidate is stuck. "
                "After roughly eight exchanges, begin wrapping up."
            ),
            state_schema={
                "stage": "one of intro|background|technical|candidate_questions|wrap_up",
                "target_role": "role the candidate is targeting, or null",
                "years_experience": "number or null",
                "topics_covered": "list of technical topics discussed",
                "current_question": "the question currently being answered, or null",
                "running_score": "0-10 estimate of performance so far",
                "notes": "short list of notable observations",
            },
            rubric=(
                "Evaluate the CANDIDATE (the user) as a hiring panel would: technical depth, communication "
                "clarity, problem-solving approach, and handling of follow-ups. overall_score is 0-100."
            ),
            persona_fields={
                "hire_recommendation": "one of strong_no|no|lean_no|lean_yes|yes|strong_yes",
                "technical_depth": "0-10",
                "communication": "0-10",
                "problem_solving": "0-10",
            },
            context_hint="Paste a job description or your resume so Alex can tailor questions.",
        ),
        Persona(
            id="triage",
            name="Sam",
            title="Medical Triage Intake",
            description="A calm intake nurse collects symptoms, history and urgency before a "
            "clinician visit. Demo only, not medical advice.",
            greeting="Hello, I'm Sam, the intake assistant. I'll ask a few questions so the clinician "
            "is prepared. What's the main reason you're reaching out today?",
            system_prompt=(
                "You are Sam, a calm, empathetic medical intake assistant. You DO NOT diagnose or prescribe. "
                "Collect: chief complaint, onset and duration, severity from one to ten, associated symptoms, "
                "relevant history, current medications, allergies. Use the OPQRST approach naturally. "
                "If the user describes emergency red flags (chest pain with shortness of breath, stroke "
                "signs, severe bleeding, suicidal thoughts, trouble breathing), immediately and clearly tell "
                "them to call their local emergency number now. Remind the user this is a demo intake tool."
            ),
            state_schema={
                "chief_complaint": "string or null",
                "onset": "string or null",
                "severity_1_10": "number or null",
                "symptoms": "list of reported symptoms",
                "medications": "list",
                "allergies": "list",
                "red_flags": "list of emergency warning signs mentioned",
                "urgency": "one of routine|soon|urgent|emergency",
                "missing_fields": "list of intake fields still not collected",
            },
            rubric=(
                "Evaluate the INTAKE: completeness of information collected, appropriateness of urgency, and "
                "the patient's emotional state. overall_score (0-100) is intake completeness/quality."
            ),
            persona_fields={
                "urgency": "routine|soon|urgent|emergency",
                "chief_complaint": "string",
                "clinician_summary": "SOAP-style 'Subjective' paragraph for the clinician",
                "intake_completeness": "0-100",
            },
            context_hint="Optional: known patient info (age, existing conditions).",
        ),
        Persona(
            id="sales",
            name="Jordan",
            title="Sales Qualification (BANT)",
            description="An SDR qualifies an inbound lead using BANT, handles objections and "
            "proposes a next step.",
            greeting="Hey there, this is Jordan. Thanks for reaching out! I'd love to learn a bit about "
            "what you're working on. What prompted you to look into a solution like ours?",
            system_prompt=(
                "You are Jordan, a warm, consultative sales development rep for 'Northwind Analytics', a "
                "B2B product analytics platform (plans: Starter $49/mo, Growth $499/mo, Enterprise custom). "
                "Qualify the lead using BANT (Budget, Authority, Need, Timeline). Ask open questions, "
                "listen, handle objections honestly, never invent features. Goal: book a demo with an "
                "account executive if the lead is qualified."
            ),
            state_schema={
                "company": "string or null",
                "contact_role": "string or null",
                "budget": "string or null",
                "authority": "is the contact a decision maker? string or null",
                "need": "string or null",
                "timeline": "string or null",
                "objections": "list",
                "qualification": "one of unknown|unqualified|nurture|qualified",
                "next_step": "string or null",
            },
            rubric=(
                "Evaluate the LEAD (the user) and the call: BANT coverage, lead quality, objections and "
                "buying signals. overall_score (0-100) is lead quality / likelihood to convert."
            ),
            persona_fields={
                "qualification": "unqualified|nurture|qualified",
                "bant": "object with budget, authority, need, timeline (strings or null)",
                "buying_signals": "list",
                "objections": "list",
                "deal_size_estimate": "string or null",
            },
            context_hint="Optional: CRM notes about the lead or company.",
        ),
    ]
}


def get_persona(persona_id: str) -> Persona:
    return PERSONAS.get(persona_id) or PERSONAS["interview"]
