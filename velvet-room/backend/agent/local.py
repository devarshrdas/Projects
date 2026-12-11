import re

from pydantic import ValidationError

from backend.agent.tools import ToolName, ToolRequest, validate_call

FUSION_INGREDIENTS = re.compile(r"\s*[+|]\s*|\s*,\s*(?:and\s+)?|\s+(?:and|with)\s+", re.I)
FUSION_QUESTIONS = (
    r"what (?:do|does) (.+?) (?:fuse (?:into|to)|make when fused|make together)",
    r"(?:what (?:happens|do i get) (?:if|when) i fuse|(?:please )?fuse) (.+?)(?: together)?",
    r"what can i (?:make|fuse) with (.+)",
    r"(?:how (?:do i |can i |to )fuse|(?:calculate )?(?:the )?fusion (?:of|between)) (.+)",
)
LOOKUP_QUESTIONS: tuple[tuple[ToolName, str], ...] = (
    ("reverse", r"how (?:do i |can i |to )(?:fuse|make|create) (.+)"),
    ("reverse", r"(?:fusion recipes? for|what fuses into) (.+)"),
    ("affinities", r"(?:what (?:is|are) )?(.+?) (?:weak|resistant) (?:to|against)"),
    ("affinities", r"(?:what (?:is|are) )?(.+?)'s (?:weakness(?:es)?|affinities|resistances)"),
    ("affinities", r"(?:what (?:is|are) (?:the )?)?(?:weakness(?:es)?|affinities) (?:of|for) (.+)"),
    ("item", r"where (?:(?:can|do) i (?:get|find|buy|obtain)|is) (.+)"),
    ("item", r"(?:item locations? for|where to (?:get|find|buy)) (.+)"),
    (
        "social_link",
        r"(?:(?:how (?:do i |can i |to )(?:start|unlock)|show me) )?(.+?)'s "
        r"(?:social link|confidant)",
    ),
    (
        "social_link",
        r"(?:(?:how (?:do i |can i |to )(?:start|unlock)|show me) (?:the )?)?"
        r"(?:social link|confidant) (?:with|for) (.+)",
    ),
    ("lore", r"(?:what is (?:the )?|show me (?:the )?)?(?:lore|story) (?:about|of|for) (.+)"),
    ("personas", r"(?:look up|search (?:for|personas for)|find (?:the )?persona) (.+)"),
)


def local_call(message: str) -> ToolRequest | None:
    question = " ".join(message.replace("’", "'").replace("“", '"').replace("”", '"').split())
    question = question.rstrip("?! .")
    for pattern in FUSION_QUESTIONS:
        match = re.fullmatch(pattern, question, re.I)
        if match is None:
            continue
        names = [part.strip().strip('"') for part in FUSION_INGREDIENTS.split(match[1])]
        if len(names) >= 2:
            return _validated("fuse", {"ingredients": [{"persona": name} for name in names]})

    for tool, pattern in LOOKUP_QUESTIONS:
        match = re.fullmatch(pattern, question, re.I)
        if match is None:
            continue
        query = match[1].strip().strip('"')
        if tool == "affinities":
            prefix = re.match(r"(?:the )?(enemy|shadow|persona)\s+", query, re.I)
            subject = "auto"
            if prefix is not None:
                query = query[prefix.end() :].strip('"')
                subject = "persona" if prefix[1].lower() == "persona" else "enemy"
            return _validated(tool, {"query": query, "subject_type": subject})
        return _validated(tool, {"query": query})
    return None


def _validated(tool: ToolName, arguments: dict[str, object]) -> ToolRequest | None:
    call = ToolRequest(tool=tool, arguments=arguments)
    try:
        validate_call(call)
    except ValidationError:
        return None
    return call
