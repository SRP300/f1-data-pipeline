"""
Story-engine core interfaces.

A *story module* turns FACTS from the warehouse into one line of a race recap.
The division of labour is deliberate:

    - SQL owns JUDGMENT   → each module's query returns the raw facts plus a
      numeric *newsworthiness score* (how much this deserves a headline).
    - Python owns EXPRESSION → the module turns those facts into words, with
      phrasing variation, pluralisation, and formatting.

Every module implements :meth:`StoryModule.run`, returning a :class:`StoryResult`.
A module that finds nothing worth saying returns ``fired=False`` (see
:meth:`StoryModule._no_story`); the assembler simply drops it.  Modules should
not raise for "no story" — an exception means a genuine bug, and the assembler
isolates those so one broken module can't sink the whole recap.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

import duckdb


@dataclass
class StoryResult:
    """The outcome of running a single story module for one race.

    Attributes:
        fired: True if the module found something worth including.
        score: Newsworthiness (higher = more headline-worthy); 0 when not fired.
        text: The rendered recap line; empty string when not fired.
        module_name: Name of the module that produced this result.
    """

    fired: bool
    score: float
    text: str
    module_name: str


class StoryModule(ABC):
    """Abstract base for every recap story module.

    Subclasses set a unique :attr:`name` and implement :meth:`run`.
    """

    #: Stable identifier for the module (used in logs and StoryResult).
    name: str = "story_module"

    @abstractmethod
    def run(
        self, con: duckdb.DuckDBPyConnection, season: int, round: int
    ) -> StoryResult:
        """Evaluate this module for a single race.

        Args:
            con: A (read-only) DuckDB connection to the warehouse.
            season: Championship year, e.g. 2025.
            round: Round number within the season (1-based).

        Returns:
            A :class:`StoryResult`.  If nothing is noteworthy, return
            ``self._no_story()`` (i.e. ``fired=False``) rather than raising.
        """

    def _no_story(self) -> StoryResult:
        """Return the canonical "nothing to report" result for this module."""
        return StoryResult(fired=False, score=0.0, text="", module_name=self.name)
