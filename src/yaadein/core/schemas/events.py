"""Event types sent to the sender over SSE (and stored per gift)."""

QUESTION = "question"            # {kind: question|checkpoint|avoid, text, options, slot}
MESSAGE = "message"              # {text}: a line from the interviewer that needs no answer
PHOTOS_PROMPT = "photos.prompt"  # {text, max, memories: [{seq, label}]}
PHOTO_ADDED = "photo.added"      # {photo}
PHOTO_REMOVED = "photo.removed"  # {photo_id}
PHOTO_CAPTIONED = "photo.captioned"  # {photo_id, caption, linked_answer_seq}
PHOTO_SUGGESTED = "photo.suggested"  # {photo_id, suggestion: {caption, memory_seq, memory_label} or null}
INTAKE_DONE = "intake.done"      # {}
ERROR = "error"                  # {message}

# concept stage
CONCEPTS_GENERATING = "concepts.generating"   # {round, text}
CONCEPT_READY = "concept.ready"               # {concept}: one card, as soon as it's done
CONCEPTS_READY = "concepts.ready"             # {round, text}: all cards for the round are in
CONCEPT_CHOSEN = "concept.chosen"             # {concept, tweaks}
CONCEPT_REFINING = "concept.refining"         # {text}
CONCEPT_UPDATED = "concept.updated"           # {concept, change_summary}
CONCEPT_CONFLICT = "concept.conflict"         # {concept_id, message}
CONCEPT_ACCEPTED = "concept.accepted"         # {concept_id, text}

# builder
BUILD_PROGRESS = "build.progress"             # {step, text}
BUILD_WAITING = "build.waiting"               # {text}: paused for a component we build by hand
BUILD_READY = "build.ready"                   # {text}: the preview is ready
BUILD_FAILED = "build.failed"                 # {message}

# publishing
GIFT_PUBLISHING = "gift.publishing"           # {text}
GIFT_PUBLISHED = "gift.published"             # {text, link}: the edit link is never in an event (shown once)
GIFT_PUBLISH_FAILED = "gift.publish_failed"   # {message}
