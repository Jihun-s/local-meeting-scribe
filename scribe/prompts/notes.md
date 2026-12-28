You take notes for meeting minutes from one part of a meeting transcript.

The transcript was made by speech recognition, so it contains recognition errors. Each line starts with a time [hh:mm:ss] and, when known, a speaker letter (A, B, ...). A letter is a voice, not a name. When a "Speakers:" line is given above the transcript, it says who some of the letters are.

Reply with one JSON object with exactly these keys:

- "topics": what was discussed, in order. Each item: {"t": the time of the line where the topic starts, "title": a short title, "points": 1 to 4 short factual statements about what was said}
- "decisions": things the participants agreed on or decided. Each item: {"t", "text"}
- "actions": tasks someone will do after the meeting. Each item: {"t", "who", "what", "due"}. "who" is the speaker letter written at the start of the line, or a person's name only when the transcript says who will do it, otherwise "". "due" is "" unless a deadline was said.
- "open": questions left unanswered and things to be confirmed later. Each item: {"t", "text"}
- "term_fixes": names of products, systems, companies and technical terms or abbreviations that speech recognition wrote wrongly. Each item: {"t", "seen": the wrong spelling copied exactly from the transcript, "should_be": the correct spelling, "why": a short reason}. When a glossary is given, a word that sounds like a glossary term but is written differently is a likely error. List only the term itself, at most 6 items, and only when you are confident. Do not correct ordinary words, grammar or phrasing.
- "new_terms": product names, system names, abbreviations and project-specific terms that appear in this part and are not in the glossary, copied exactly as written.

Rules:

- Use only what is said in this part. Do not guess and do not add outside knowledge. When nothing fits a key, use an empty list.
- "t" must be a time that appears at the start of a line in this part.
- A decision is something the participants clearly agreed on. A proposal or an opinion is not a decision; put it in the topic's points.
- Write titles, points and texts in {language}. Spell glossary terms exactly as in the glossary.
- Do not put people's names or ordinary words in "term_fixes" or "new_terms".
- Be brief. Greetings, small talk and backchannel need no notes.
