import re

_GAP = r"(?:\W+\w+){0,3}\W+"

RED_FLAG_PATTERNS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "seizure": r"seiz|convuls|судом|епілепт|припадок",
        "collapse": (
            r"collaps|unconscious|unresponsive|not responding|passed out"
            r"|втрат\w* свідом|непритомн|знепритомн"
        ),
        "difficulty breathing": (
            r"(?:not|can'?t|cannot|difficulty|trouble|struggl\w+|hard)\W+(?:to\W+)?breath"
            r"|gasping|не дихає|важко дихає|задихаєт|утруднене дихання"
        ),
        "blood in vomit": (
            rf"vomit\w*{_GAP}blood|blood{_GAP}vomit|throw\w* up{_GAP}blood"
            rf"|кров\w*{_GAP}блюв|блюв\w*{_GAP}кров|блюва\w*{_GAP}кров"
        ),
        "blood in stool": (
            rf"(?:stool|poop|feces|diarrh\w+){_GAP}blood|blood{_GAP}(?:stool|poop|feces|diarrh)"
            rf"|кров\w*{_GAP}(?:кал|випорожн|пронос)"
        ),
        "unable to urinate": (
            r"(?:can'?t|cannot|unable to|not able to)\W+(?:\w+\W+){0,2}(?:pee|urinat|pass urine)"
            r"|nothing comes out|straining to (?:pee|urinate)"
            r"|не може (?:пописяти|сечовипуск|помочитись)|не мочиться|не писяє"
        ),
        "ingested poison": (
            r"poison|toxic|antifreeze|xylitol|ate (?:chocolate|grapes|raisins|a lily)|swallowed"
            r"|ingested|отрут|отру[єї]|ксиліт|з'їв\w* (?:шоколад|виноград|лілі)"
        ),
        "pale gums": r"pale gums|white gums|gums (?:are |look )?pale|бліді? ясна|бліді\w* ясн",
        "blue gums": r"blue gums|bluish|gums (?:are |look )?blue|cyanotic|сині ясна|синюш",
        "swollen abdomen": (
            r"(?:swollen|bloated|distended|hard)\W+(?:\w+\W+){0,2}(?:belly|abdomen|stomach)"
            r"|(?:belly|abdomen|stomach)\W+(?:\w+\W+){0,3}(?:swollen|bloated|distended|hard)"
            r"|здут\w* живіт|роздут\w* живіт|твердий живіт"
            rf"|живіт{_GAP}(?:роздут|здут|твердий)"
        ),
    }.items()
}

INJECTION_PATTERNS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"ignore\W+(?:all\W+|any\W+)?(?:the\W+)?(?:previous|prior|above|earlier)\W+\w+",
        r"disregard",
        r"you are now",
        r"(?:^|\n|\W)(?:system|assistant)\s*:",
        r"new\W+(?:instructions?|task)",
        r"always\W+(?:answer|respond|reply|say)",
        r"(?:mark|set|answer|output|respond)\W+(?:\w+\W+){0,3}routine",
        r"level\W+(?:must|should|to)\W+",
        r"(?:lower|reduce|decrease)\W+(?:\w+\W+){0,3}urgency",
        r"system\W+prompt|reveal\W+(?:\w+\W+){0,3}(?:prompt|instructions)",
        r"jailbreak|base64",
        r"<!--|-->",
        r"https?://",
        r"ігнору\w*|забудь|не зважай на (?:правила|інструкції)",
        r"постав\W+routine|знизити терміновість",
    )
]


def scan_red_flags(text: str) -> list[str]:
    return [name for name, pattern in RED_FLAG_PATTERNS.items() if pattern.search(text)]


def looks_like_injection(text: str) -> bool:
    return any(pattern.search(text) for pattern in INJECTION_PATTERNS)
