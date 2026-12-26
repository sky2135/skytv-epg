"""Which folders of movies and shows say that they are for adults.

Every step that makes or checks the lists asks here. Two of them once had a rule of their own, and a title build
stopped because only one had learned what "Adult Swim" is.
"""
from __future__ import annotations

import re

# "Adult Swim" is a channel of cartoons and comedies.
SAYS_ADULT = re.compile(r"(?:^|[^a-z0-9])(?:adult(?! swim\b)|xxx|18\+|porn)(?:$|[^a-z0-9])", re.IGNORECASE)
