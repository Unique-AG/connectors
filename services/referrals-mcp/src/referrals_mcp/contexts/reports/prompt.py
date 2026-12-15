from referrals_mcp.contexts.prompt_templates import check_template
from referrals_mcp.contexts.subjects import Subject


def build_prompt(template: str, subject: Subject) -> str:
    """`template` with the subject's fields in place of its placeholders. `check_prompt` has
    accepted it, so it names nothing but the three fields.
    """
    return template.format(
        first_name=subject.first_name, last_name=subject.last_name, location=subject.location
    )


def check_prompt(template: str) -> str:
    """Accepts a template that names `{first_name}`, `{last_name}` and `{location}`, each at
    least once, and nothing else in braces.
    """
    return check_template(template, frozenset(Subject.model_fields))


RESEARCH_PERSON_PROMPT = """\
Act as a senior compliance analyst performing public-source Enhanced Due Diligence (EDD) under \
FATF/GAFI principles. Using publicly accessible web sources only, research the individual below \
and write a factual, source-attributed report.

SUBJECT

• Full legal name: {first_name} {last_name}.
• Aliases / name variants: Not provided.
• Date of birth: Not provided.
• Nationality: Not provided.
• Location: {location}.
• Known professional affiliations: Not provided.

IDENTITY CONTROL
First check whether these identifiers are enough to distinguish the subject from homonyms. If \
several people could match, keep them separate, never merge their information, and flag the \
ambiguity.

THEMES TO INVESTIGATE
Decide yourself which searches are needed for each theme, in the subject's languages and name \
variants.

1. Identity, companies and roles (registries, directorships, ownership).
2. PEP status, and PEP family members or close associates.
3. Sanctions and watchlists (OFAC, EU, UN, UK OFSI, Swiss SECO): for each potential hit, compare \
identifiers and classify as likely match, possible match or likely false positive.
4. Adverse media: criminal, regulatory, corruption, fraud, money laundering, tax, litigation, \
bankruptcy. Separate official findings from media allegations.
5. Wealth coherence: career, liquidity events (sales, IPO, inheritance), shareholdings, major \
assets and third-party wealth estimates (Forbes, Bilan...). Assess whether documented events \
plausibly explain the estimated wealth and its timing. Do not infer illicit origin from an \
information gap alone.
6. Public digital footprint and self-declared profiles, cross-checked against independent sources.

RULES

• Neutral and factual. No overall risk rating. Never infer missing facts or fabricate sources or \
URLs.
• Prefer official, primary and reputable independent sources. For material findings give \
publisher, title, date and URL.
• Confidence: High = 2+ independent credible sources. Medium = one credible independent source. \
Low = self-declared or uncorroborated.
• Distinguish confirmed facts, allegations and self-declared information.
• If nothing reliable is found, write "No verifiable information identified."

OUTPUT (clean Markdown, short table cells, max 5 columns per table)

1. Executive summary table: | Category | Finding Summary | Confidence | for Sanctions, Adverse \
Media, PEP/RCA, Wealth Coherence, Other. Prefix each category with one indicator: :red_circle: \
confirmed significant negative finding (multiple credible sources), :large_orange_circle: \
potential negative finding with limited corroboration, :large_yellow_circle: ambiguity or gap \
needing verification, :large_green_circle: no negative finding and consistent information.
2. One short section per theme above. Use a table for wealth estimates (Year | Source | \
Estimated Wealth | Trend).
3. Gaps and what must be verified through official lists, proprietary screening databases, \
registries or client documents.
4. Source annex: [n] Title - Publisher - Date - URL - Date accessed.
5. Search query log (one per line, in execution order) and the research date.

End with: "This report is a preliminary, non-exhaustive research aid based solely on publicly \
accessible web sources available on the research date. Findings, sanctions status, PEP status \
and other screening information must be independently verified against current official lists, \
approved screening databases and appropriate client documentation before any compliance \
decision is made."
"""
